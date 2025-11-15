"""Discord 医師国家試験Bot（Phase 1）
- OpenAI GPT-4o-miniとの連携
- チャンネル制限、リアルタイムコスト表示、統計コマンド
"""
import asyncio
import logging
import os
import signal
from typing import Optional
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
import time
from collections import deque
import hashlib
import contextlib
try:
    import fcntl  # type: ignore
except Exception:
    fcntl = None  # type: ignore

import discord
from discord.ext import commands
from typing import Optional as _Optional

try:
    from openai import OpenAI
except Exception:
    OpenAI = None  # type: ignore

try:
    # Optional: load .env if present
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    # dotenv is optional at runtime; fail silently if not installed
    pass


def create_logger() -> logging.Logger:
    logger = logging.getLogger("med-nat-exam-bot")
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    return logger


logger = create_logger()

def _safe_float(text: Optional[str], default: float) -> float:
    """文字列をfloatに変換。失敗時はdefaultを返す。"""
    try:
        return float(text) if text is not None and text != "" else default
    except Exception:
        return default

def _format_timedelta(delta: "timedelta") -> str:
    """timedeltaを 'X時間Y分Z秒' 形式に整える。"""
    total_seconds = int(delta.total_seconds())
    hours, rem = divmod(total_seconds, 3600)
    minutes, seconds = divmod(rem, 60)
    parts: list[str] = []
    if hours:
        parts.append(f"{hours}時間")
    if minutes:
        parts.append(f"{minutes}分")
    parts.append(f"{seconds}秒")
    return "".join(parts)

def _format_currency_usd(amount: float) -> str:
    """USD通貨表記。小額は4桁、小数第2位は常に保持。"""
    if amount == 0:
        return "0.00"
    if abs(amount) < 1:
        s = f"{amount:,.4f}"
    else:
        s = f"{amount:,.2f}"
    # 末尾の不要な0は小数第2位までは保持
    return s

def _format_currency_jpy(amount: float) -> str:
    """JPY通貨表記。小額でも小数第2位まで表示。"""
    return f"{amount:,.2f}"

def _deduplicate_text(text: str) -> str:
    """簡易的に重複段落/行/文を除去し、読みやすい応答に整えます。類似度が高い段落も抑制します。"""
    # 段落単位でユニーク化（空行で分割）
    paragraphs = [p.strip() for p in text.strip().split("\n\n") if p.strip()]
    seen: set[str] = set()
    unique_paragraphs: list[str] = []
    def words(s: str) -> set[str]:
        return set(" ".join(s.lower().split()).split())
    def similar(a: str, b: str) -> float:
        wa, wb = words(a), words(b)
        if not wa or not wb:
            return 0.0
        inter = len(wa & wb)
        union = len(wa | wb)
        return inter / union
    for p in paragraphs:
        # 正規化して比較（小文字化・末尾句読点の除去）
        norm = " ".join(p.lower().split()).rstrip("。．.")
        if norm in seen:
            continue
        # 直近の段落と高類似ならスキップ
        if unique_paragraphs and similar(unique_paragraphs[-1], p) >= 0.8:
            continue
        seen.add(norm)
        # 行内の重複も軽減
        lines = [ln.strip() for ln in p.splitlines() if ln.strip()]
        uniq_lines: list[str] = []
        seen_ln: set[str] = set()
        for ln in lines:
            nln = " ".join(ln.lower().split()).rstrip("。．.")
            if nln in seen_ln:
                continue
            seen_ln.add(nln)
            uniq_lines.append(ln)
        # 文単位での重複も抑制
        try:
            import re
            sentence_candidates = re.split(r"(?<=[。．.!?？])\s*", "\n".join(uniq_lines))
            sent_seen: list[str] = []
            filtered_sents: list[str] = []
            for s in sentence_candidates:
                s_clean = s.strip()
                if not s_clean:
                    continue
                if any(similar(s_clean, prev) >= 0.85 for prev in sent_seen):
                    continue
                sent_seen.append(s_clean)
                filtered_sents.append(s_clean)
            unique_paragraphs.append("\n".join(filtered_sents))
        except Exception:
            unique_paragraphs.append("\n".join(uniq_lines))
    # 連続する空段落を除外
    compact = [p for p in unique_paragraphs if p.strip()]
    return "\n\n".join(compact)


def build_intents() -> discord.Intents:
    intents = discord.Intents.default()
    # Phase 1: 基本機能用に推奨のIntentを有効化（ダッシュボード側はON済み前提）
    intents.guilds = True
    intents.members = True
    intents.message_content = True
    intents.presences = True
    return intents


class MedNatExamBot(commands.Bot):
    """医師国家試験 学習支援用Discord Bot。"""
    def __init__(self) -> None:
        super().__init__(command_prefix="!", intents=build_intents())
        # OpenAI初期化
        self.openai_client: _Optional["OpenAI"] = None
        self._init_openai()
        # チャンネル制限
        self.allowed_channel_ids: _Optional[set[int]] = None
        self._init_allowed_channels()
        # ログ詳細レベルはINFOのまま。必要時はDEBUGに引き上げてください。
        # 統計・費用表示
        self.stats = self._init_stats()
        self.show_token_info: bool = os.getenv("SHOW_TOKEN_INFO", "true").lower() == "true"
        self.exchange_rate_jpy: float = _safe_float(os.getenv("EXCHANGE_RATE"), default=150.0)
        # 重複処理ガード（直近のメッセージIDを保持）
        self._recent_message_ids: deque[int] = deque()
        self._recent_message_id_set: set[int] = set()
        # 短期デデュープ（同一チャンネル×内容ハッシュを一定時間抑止）
        self._recent_content_seen: dict[tuple[int, str], float] = {}
        self._content_dedupe_window_sec: float = 10.0

    def _init_openai(self) -> None:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            logger.warning("環境変数 OPENAI_API_KEY が設定されていません。OpenAI応答は無効です。")
            return
        if OpenAI is None:
            logger.warning("openai パッケージが見つかりません。`pip install openai` を実行してください。")
            return
        try:
            # OpenAI SDKは環境変数からキーを読み取るため、生成のみでOK
            self.openai_client = OpenAI()
            logger.info("OpenAIクライアントを初期化しました。")
        except Exception as e:
            logger.exception("OpenAIクライアント初期化に失敗しました: %s", e)
            self.openai_client = None

    def _init_allowed_channels(self) -> None:
        raw = os.getenv("ALLOWED_CHANNEL_IDS", "").strip()
        if not raw:
            self.allowed_channel_ids = None
            return
        ids: set[int] = set()
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            try:
                ids.add(int(part))
            except ValueError:
                logger.warning("ALLOWED_CHANNEL_IDS に数値以外の値が含まれています: %s", part)
        self.allowed_channel_ids = ids if ids else None

    def _is_channel_allowed(self, channel: discord.abc.GuildChannel) -> bool:
        # 制限が無い場合は常に許可
        if self.allowed_channel_ids is None:
            return True
        ids_to_check = {getattr(channel, "id", None)}
        # スレッドの場合のみ親チャンネルIDも許可対象として考慮
        try:
            import discord as _d
            if isinstance(channel, _d.Thread):
                parent_id = getattr(channel, "parent_id", None)
                if parent_id:
                    ids_to_check.add(parent_id)
        except Exception:
            pass
        # Noneを除去
        ids_to_check.discard(None)
        return not ids_to_check.isdisjoint(self.allowed_channel_ids)

    # ===== Stats =====
    @dataclass
    class RequestRecord:
        timestamp: datetime
        prompt_tokens: int
        completion_tokens: int
        total_tokens: int
        cost_usd: float
        cost_jpy: float
        success: bool
        error_message: str | None = None

    @dataclass
    class BotStats:
        start_time: datetime
        total_requests: int = 0
        successful_requests: int = 0
        failed_requests: int = 0
        total_prompt_tokens: int = 0
        total_completion_tokens: int = 0
        total_tokens: int = 0
        total_cost_usd: float = 0.0
        total_cost_jpy: float = 0.0
        request_history: list["MedNatExamBot.RequestRecord"] = field(default_factory=list)

    def _init_stats(self) -> "MedNatExamBot.BotStats":
        """統計情報オブジェクトを初期化します。"""
        return self.BotStats(start_time=datetime.now(timezone.utc))

    def _record_request(
        self,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
        cost_usd: float,
        cost_jpy: float,
        success: bool,
        error_message: str | None = None,
    ) -> None:
        """統計情報へリクエスト結果を記録します。"""
        self.stats.total_requests += 1
        if success:
            self.stats.successful_requests += 1
        else:
            self.stats.failed_requests += 1
        self.stats.total_prompt_tokens += max(0, prompt_tokens)
        self.stats.total_completion_tokens += max(0, completion_tokens)
        self.stats.total_tokens += max(0, total_tokens)
        self.stats.total_cost_usd += max(0.0, cost_usd)
        self.stats.total_cost_jpy += max(0.0, cost_jpy)
        rec = self.RequestRecord(
            timestamp=datetime.now(timezone.utc),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            cost_usd=cost_usd,
            cost_jpy=cost_jpy,
            success=success,
            error_message=error_message,
        )
        # 履歴は直近100件までに制限
        self.stats.request_history.append(rec)
        if len(self.stats.request_history) > 100:
            self.stats.request_history = self.stats.request_history[-100:]

    @staticmethod
    def _calculate_cost(prompt_tokens: int, completion_tokens: int, exchange_rate_jpy: float) -> tuple[float, float]:
        """費用(USD, JPY)を計算して返します。GPT-4o-miniのレートを使用。"""
        # USD per token
        usd_per_prompt = 0.150 / 1_000_000.0
        usd_per_completion = 0.600 / 1_000_000.0
        cost_usd = prompt_tokens * usd_per_prompt + completion_tokens * usd_per_completion
        cost_jpy = cost_usd * exchange_rate_jpy
        return cost_usd, cost_jpy

    @staticmethod
    def _format_uptime(start_time: datetime) -> str:
        """起動からの稼働時間を人間に読みやすい文字列に変換します。"""
        delta = datetime.now(timezone.utc) - start_time
        return _format_timedelta(delta)

    @staticmethod
    def _format_number(num: float | int) -> str:
        """3桁区切りの数値文字列を返します。"""
        if isinstance(num, int):
            return f"{num:,}"
        return f"{num:,.4f}".rstrip("0").rstrip(".")

    # ===== Stats Command Helpers =====
    async def _send_stats_basic(self, ctx: commands.Context) -> None:
        """基本統計情報をEmbedで送信します。"""
        embed = discord.Embed(title="📊 Bot統計情報", color=0x9B59B6)
        st = self.stats
        uptime = self._format_uptime(st.start_time)
        success_rate = (st.successful_requests / st.total_requests * 100.0) if st.total_requests else 0.0
        # 起動情報
        embed.add_field(
            name="⏰ 起動情報",
            value=f"起動時刻: {st.start_time.astimezone().strftime('%Y-%m-%d %H:%M:%S')}\n稼働時間: {uptime}",
            inline=False,
        )
        # リクエスト統計
        embed.add_field(
            name="📈 リクエスト統計",
            value=(
                f"総リクエスト: {self._format_number(st.total_requests)}回\n"
                f"成功: {self._format_number(st.successful_requests)}回 / 失敗: {self._format_number(st.failed_requests)}回\n"
                f"成功率: {success_rate:.1f}%"
            ),
            inline=False,
        )
        # トークン
        embed.add_field(
            name="🎯 トークン使用量",
            value=(
                f"入力: {self._format_number(st.total_prompt_tokens)}\n"
                f"出力: {self._format_number(st.total_completion_tokens)}\n"
                f"合計: {self._format_number(st.total_tokens)}"
            ),
            inline=False,
        )
        # 費用
        embed.add_field(
            name="💰 費用",
            value=(
                f"合計: ${_format_currency_usd(st.total_cost_usd)}\n"
                f"合計: ¥{_format_currency_jpy(st.total_cost_jpy)}"
            ),
            inline=False,
        )
        # 平均
        avg_tokens = (st.total_tokens / st.total_requests) if st.total_requests else 0.0
        avg_cost_jpy = (st.total_cost_jpy / st.total_requests) if st.total_requests else 0.0
        embed.add_field(
            name="📊 平均",
            value=(
                f"1リクエストあたり: {self._format_number(avg_tokens)} トークン\n"
                f"1リクエストあたり: ¥{self._format_number(avg_cost_jpy)}"
            ),
            inline=False,
        )
        await ctx.send(embed=embed)

    async def _send_stats_detail(self, ctx: commands.Context) -> None:
        """詳細統計情報をEmbedで送信します。"""
        embed = discord.Embed(title="📊 詳細統計情報", color=0x9B59B6)
        st = self.stats
        await self._append_basic_blocks(embed)
        # 使用傾向
        if st.request_history:
            max_tokens = max(r.total_tokens for r in st.request_history)
            min_tokens = min(r.total_tokens for r in st.request_history)
            avg_resp_tokens = sum(r.completion_tokens for r in st.request_history) / len(st.request_history)
        else:
            max_tokens = min_tokens = avg_resp_tokens = 0
        embed.add_field(
            name="📈 使用傾向",
            value=(
                f"最大トークン: {self._format_number(max_tokens)} (1回)\n"
                f"最小トークン: {self._format_number(min_tokens)} (1回)\n"
                f"平均応答: {self._format_number(avg_resp_tokens)} トークン"
            ),
            inline=False,
        )
        # 時間帯分析（過去1時間）
        one_hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
        recent = [r for r in st.request_history if r.timestamp >= one_hour_ago]
        recent_cost = sum(r.cost_jpy for r in recent)
        embed.add_field(
            name="⏱️ 時間帯分析（過去1時間）",
            value=(
                f"リクエスト数: {self._format_number(len(recent))}\n"
                f"費用: ¥{self._format_number(recent_cost)}"
            ),
            inline=False,
        )
        # エラー分析
        error_count = sum(1 for r in st.request_history if not r.success)
        error_rate = (error_count / len(st.request_history) * 100.0) if st.request_history else 0.0
        last_error = next((r.error_message for r in reversed(st.request_history) if not r.success and r.error_message), "なし")
        embed.add_field(
            name="📉 エラー分析",
            value=(
                f"エラー率: {error_rate:.1f}%\n"
                f"直近のエラー: {last_error or 'なし'}"
            ),
            inline=False,
        )
        await ctx.send(embed=embed)

    async def _send_stats_cost(self, ctx: commands.Context) -> None:
        """費用予測をEmbedで送信します。"""
        embed = discord.Embed(title="💰 費用予測", color=0x9B59B6)
        st = self.stats
        now = datetime.now(timezone.utc)
        elapsed_hours = max((now - st.start_time).total_seconds() / 3600.0, 1e-9)
        jpy_per_hour = st.total_cost_jpy / elapsed_hours
        # 予測
        pred_day = jpy_per_hour * 24
        pred_week = jpy_per_hour * 24 * 7
        pred_month = jpy_per_hour * 24 * 30
        # 警告
        warn = []
        if (st.total_cost_usd / elapsed_hours * 24) > 1.0:
            warn.append("1日$1超過予測")
        if (st.total_cost_usd / elapsed_hours * 24 * 7) > 5.0:
            warn.append("1週間$5超過予測")
        warn_text = "・" + "\n・".join(warn) if warn else "現在のペースは問題ありません"
        # 現在まで
        embed.add_field(
            name="📊 現在までの費用",
            value=f"合計: ${_format_currency_usd(st.total_cost_usd)} (¥{_format_currency_jpy(st.total_cost_jpy)})",
            inline=False,
        )
        # 使用ペース
        embed.add_field(
            name="📈 使用ペース",
            value=f"1時間あたり: ¥{_format_currency_jpy(jpy_per_hour)}",
            inline=False,
        )
        # 予測
        embed.add_field(
            name="🔮 予測",
            value=(
                f"今日: ¥{_format_currency_jpy(pred_day)}\n"
                f"今週: ¥{_format_currency_jpy(pred_week)}\n"
                f"今月: ¥{_format_currency_jpy(pred_month)}"
            ),
            inline=False,
        )
        # 警告
        embed.add_field(name="✅ 評価", value=warn_text, inline=False)
        await ctx.send(embed=embed)

    async def _reset_stats(self, ctx: commands.Context) -> None:
        """統計情報を管理者のみリセットします。"""
        if not getattr(ctx.author.guild_permissions, "administrator", False):
            await ctx.send("管理者のみ実行可能です。")
            return
        self.stats = self._init_stats()
        await ctx.send("統計情報をリセットしました。")

    async def _append_basic_blocks(self, embed: discord.Embed) -> None:
        """基本統計のブロックを既存のEmbedに追加します。"""
        st = self.stats
        uptime = self._format_uptime(st.start_time)
        success_rate = (st.successful_requests / st.total_requests * 100.0) if st.total_requests else 0.0
        embed.add_field(
            name="⏰ 起動情報",
            value=f"起動時刻: {st.start_time.astimezone().strftime('%Y-%m-%d %H:%M:%S')}\n稼働時間: {uptime}",
            inline=False,
        )
        embed.add_field(
            name="📈 リクエスト統計",
            value=(
                f"総リクエスト: {self._format_number(st.total_requests)}回\n"
                f"成功: {self._format_number(st.successful_requests)}回 / 失敗: {self._format_number(st.failed_requests)}回\n"
                f"成功率: {success_rate:.1f}%"
            ),
            inline=False,
        )
        embed.add_field(
            name="🎯 トークン使用量",
            value=(
                f"入力: {self._format_number(st.total_prompt_tokens)}\n"
                f"出力: {self._format_number(st.total_completion_tokens)}\n"
                f"合計: {self._format_number(st.total_tokens)}"
            ),
            inline=False,
        )
        embed.add_field(
            name="💰 費用",
            value=(
                f"合計: ${_format_currency_usd(st.total_cost_usd)}\n"
                f"合計: ¥{_format_currency_jpy(st.total_cost_jpy)}"
            ),
            inline=False,
        )

    async def setup_hook(self) -> None:
        # プレフィックスコマンドを登録
        @self.command(name="ping", help="Botの応答速度を表示します")
        async def ping_command(ctx: commands.Context) -> None:
            latency_ms = round(self.latency * 1000)
            await ctx.send(f"Pong! {latency_ms}ms")
        # 統計コマンド
        @self.command(name="stats", help="Botの統計情報を表示します")
        async def stats_command(ctx: commands.Context, arg: str | None = None) -> None:
            if arg and arg.lower() == "detail":
                await self._send_stats_detail(ctx)
            elif arg and arg.lower() == "cost":
                await self._send_stats_cost(ctx)
            elif arg and arg.lower() == "reset":
                await self._reset_stats(ctx)
            else:
                await self._send_stats_basic(ctx)

    async def on_ready(self) -> None:
        logger.info("Logged in as %s (ID: %s)", self.user, getattr(self.user, "id", "unknown"))
        activity = discord.Game(name="医師国試 | !ping で応答確認")
        await self.change_presence(status=discord.Status.online, activity=activity)
        # 許可チャンネル数を表示
        if self.allowed_channel_ids is None:
            logger.info("許可チャンネル: 制限なし（全チャンネルで反応）")
        else:
            # 最大10件までプレビュー
            preview = list(self.allowed_channel_ids)[:10]
            logger.info("許可チャンネル数: %d (例: %s)", len(self.allowed_channel_ids), preview)
        logger.info("費用表示: %s, 為替レート: JPY=%.2f/USD", "ON" if self.show_token_info else "OFF", self.exchange_rate_jpy)

    async def on_command_error(self, ctx: commands.Context, error: commands.CommandError) -> None:
        logger.error("Command error: %s", error)
        try:
            await ctx.reply("エラーが発生しました。もう一度お試しください。")
        except Exception:
            pass

    async def on_message(self, message: discord.Message) -> None:
        # Bot自身のメッセージは無視
        if message.author.bot:
            return
        # DMはスキップ（サーバー内チャンネルのみ対象）
        try:
            import discord as _d
            if isinstance(message.channel, _d.DMChannel):
                logger.info("DMのためスキップ")
                return
        except Exception:
            pass
        # 先にコマンドを処理（AI応答は行わない）
        try:
            prefix = self.command_prefix if isinstance(self.command_prefix, str) else "!"
            if isinstance(prefix, str) and message.content.strip().startswith(prefix):
                await self.process_commands(message)
                return
        except Exception:
            # 失敗時でも通常処理を続行
            pass
        # 短期デデュープ（同一チャンネル×同一コンテンツは一定時間内スキップ）
        try:
            normalized = " ".join(message.content.strip().split())
            content_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]
            key = (getattr(message.channel, "id", 0), content_hash)
            now_ts = time.monotonic()
            last_ts = self._recent_content_seen.get(key)
            if last_ts is not None and (now_ts - last_ts) < self._content_dedupe_window_sec:
                logger.info("短期デデュープでスキップ: channel_id=%s hash=%s", key[0], content_hash)
                return
            self._recent_content_seen[key] = now_ts
        except Exception:
            pass
        # システムメッセージは無視
        try:
            import discord as _d
            if getattr(message, "type", _d.MessageType.default) is not _d.MessageType.default:
                logger.info("システムメッセージのためスキップ: message_id=%s type=%s", message.id, message.type)
                return
        except Exception:
            pass
        # チャンネル制限（未設定なら全許可）
        if not self._is_channel_allowed(message.channel):  # type: ignore[arg-type]
            parent_id = getattr(message.channel, "parent_id", None)
            logger.info(
                "チャンネル制限によりスキップ: channel_id=%s parent_id=%s",
                getattr(message.channel, "id", None),
                parent_id,
            )
            return
        else:
            parent_id = getattr(message.channel, "parent_id", None)
            logger.info(
                "許可チャンネルで処理: channel_id=%s parent_id=%s message_id=%s",
                getattr(message.channel, "id", None),
                parent_id,
                getattr(message, "id", None),
            )
        # 重複ガード：同一message.idは一度だけ処理
        try:
            if message.id in self._recent_message_id_set:
                logger.info("重複イベントのためスキップ: message_id=%s", message.id)
                return
            self._recent_message_id_set.add(message.id)
            self._recent_message_ids.append(message.id)
            # サイズを適度に制御（>500なら左から300件削除）
            if len(self._recent_message_ids) > 500:
                for _ in range(300):
                    if not self._recent_message_ids:
                        break
                    old = self._recent_message_ids.popleft()
                    self._recent_message_id_set.discard(old)
        except Exception:
            pass
        # OpenAI応答に置き換え
        if self.openai_client is None:
            await message.channel.send("OpenAI APIキーが未設定のため、返信できません。")
            return
        try:
            prompt = message.content.strip()
            if not prompt:
                return
            start_ts = time.monotonic()
            resp = self.openai_client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": "あなたは医師国家試験の学習を支援するアシスタントです。簡潔で正確に、重複や言い換えの繰り返しを避けて要点のみを回答してください。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
                max_tokens=700,
            )
            ai_text = (resp.choices[0].message.content or "").strip()
            # 重複除去
            ai_text = _deduplicate_text(ai_text)
            if not ai_text:
                ai_text = "応答を生成できませんでした。"
            elapsed_s = max(0.0, time.monotonic() - start_ts)
            mm = int(elapsed_s // 60)
            ss = int(round(elapsed_s % 60))
            duration_str = f"{mm:02d}:{ss:02d}"
            char_count = len(ai_text)
            # usage/cost
            usage = getattr(resp, "usage", None)
            prompt_tokens = getattr(usage, "prompt_tokens", 0) if usage else 0
            completion_tokens = getattr(usage, "completion_tokens", 0) if usage else 0
            total_tokens = getattr(usage, "total_tokens", prompt_tokens + completion_tokens) if usage else (prompt_tokens + completion_tokens)
            cost_usd, cost_jpy = self._calculate_cost(prompt_tokens, completion_tokens, self.exchange_rate_jpy)
            # 生成がトークン上限で打ち切られた場合は、最大1回のみ続きの生成を実施
            try:
                finish_reason = getattr(resp.choices[0], "finish_reason", None)
                if finish_reason == "length":
                    cont_messages = [
                        {"role": "system", "content": "前回の回答の続きを、重複や前置きなく箇条書きや段落の途中から直接続けてください。"},
                        {"role": "assistant", "content": ai_text},
                        {"role": "user", "content": "続きのみを出力してください。"},
                    ]
                    resp2 = self.openai_client.chat.completions.create(
                        model="gpt-4o-mini",
                        messages=cont_messages,
                        temperature=0.2,
                        max_tokens=500,
                    )
                    more_text = (resp2.choices[0].message.content or "").strip()
                    more_text = _deduplicate_text(more_text)
                    if more_text:
                        ai_text = (ai_text + "\n\n" + more_text).strip()
                    # usageの加算
                    usage2 = getattr(resp2, "usage", None)
                    if usage2:
                        prompt_tokens += getattr(usage2, "prompt_tokens", 0)
                        completion_tokens += getattr(usage2, "completion_tokens", 0)
                        total_tokens += getattr(usage2, "total_tokens", 0)
                        add_usd, add_jpy = self._calculate_cost(
                            getattr(usage2, "prompt_tokens", 0), getattr(usage2, "completion_tokens", 0), self.exchange_rate_jpy
                        )
                        cost_usd += add_usd
                        cost_jpy += add_jpy
            except Exception:
                pass

            logger.info("トークン使用: 入力[%s], 出力[%s], 合計[%s]", prompt_tokens, completion_tokens, total_tokens)
            logger.info("費用: $%s (¥%s)", self._format_number(cost_usd), self._format_number(cost_jpy))
            logger.info(
                "累積: リクエスト[%s]回, 総トークン[%s], 総費用$[%s]",
                self.stats.total_requests + 1,
                self._format_number(self.stats.total_tokens + total_tokens),
                self._format_number(self.stats.total_cost_usd + cost_usd),
            )
            logger.info("生成時間: %s, 文字数: %s", duration_str, char_count)

            # 本文は分割送信。各チャンクはDiscord上限を考慮し約1800文字まで。
            chunks: list[str] = []
            max_chunk = 1800
            text = ai_text
            while text:
                chunks.append(text[:max_chunk])
                text = text[max_chunk:]
            # 最後のチャンクにメトリクスを追記
            suffix_lines = [f"\n\n=========\n⏱️ 時間: {duration_str} | 文字数: {char_count}"]
            if self.show_token_info and usage:
                suffix_lines.append(f"\n💡 トークン: ⬆️{prompt_tokens} + ⬇️{completion_tokens} = {total_tokens}")
                suffix_lines.append(f"\n💰 費用: ${_format_currency_usd(cost_usd)} (¥{_format_currency_jpy(cost_jpy)})")
            suffix = "".join(suffix_lines)
            if chunks:
                for i, ch in enumerate(chunks):
                    if i == len(chunks) - 1:
                        # 最終チャンクにのみメトリクスを追加し、上限内に収める
                        tail = (ch + suffix)
                        await message.channel.send(tail[:1990])
                    else:
                        await message.channel.send(ch)

            # 統計記録
            self._record_request(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                cost_usd=cost_usd,
                cost_jpy=cost_jpy,
                success=True,
                error_message=None,
            )
        except Exception as e:
            logger.exception("OpenAI応答生成でエラー: %s", e)
            await message.channel.send("AI応答の生成中にエラーが発生しました。しばらくしてから再度お試しください。")
            # 統計記録（失敗）
            self._record_request(
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                cost_usd=0.0,
                cost_jpy=0.0,
                success=False,
                error_message=str(e),
            )


def get_token() -> Optional[str]:
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        logger.error("環境変数 DISCORD_TOKEN が設定されていません。")
        return None
    return token


async def main() -> None:
    # 単一インスタンスロック（同ディレクトリの .bot.lock を使用）
    lock_file = None
    if fcntl is not None:
        try:
            lock_file = open(os.path.join(os.path.dirname(__file__), ".bot.lock"), "w")
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            lock_file.write(str(os.getpid()))
            lock_file.flush()
        except Exception:
            logger.error("別インスタンスが動作中のため起動を中止します。")
            if lock_file:
                with contextlib.suppress(Exception):
                    lock_file.close()
            return
    token = get_token()
    if not token:
        return

    bot = MedNatExamBot()

    # Graceful shutdown
    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    def _signal_handler() -> None:
        logger.info("Shutdown signal received. Closing bot...")
        stop_event.set()

    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, _signal_handler)
            except NotImplementedError:
                # Windowsなどsignal未対応環境
                pass
    except Exception:
        pass

    async with bot:
        bot_task = asyncio.create_task(bot.start(token))
        await stop_event.wait()
        await bot.close()
        await bot_task
    # ロック開放
    if lock_file:
        with contextlib.suppress(Exception):
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            lock_file.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
 
