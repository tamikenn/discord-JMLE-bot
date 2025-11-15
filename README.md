# 医師国家試験 AI学習支援Bot

Discord上で動作する、医師国家試験受験生のためのAI学習支援プラットフォーム

## 🌟 特徴
- AIによる24時間対応: GPT-4o-miniによる即座の質問回答
- チャンネル制限機能: 指定チャンネルのみで動作（`ALLOWED_CHANNEL_IDS`）
- トークン・費用追跡: リアルタイムで使用量とコストを可視化（USD/JPY）
- 統計機能: `!stats`, `!stats detail`, `!stats cost`, `!stats reset`
- 応答メトリクス: 生成時間・文字数・トークン使用量・費用を表示（任意）

## 📋 機能一覧
### 基本機能
- AI応答 (OpenAI GPT-4o-mini)
- 指定チャンネル制限（スレッドは親チャンネルIDで許可）
- 包括的なログ（`bot.log`）

### 統計機能
- `!stats` - 基本統計
- `!stats detail` - 詳細統計
- `!stats cost` - 費用予測
- `!stats reset` - 統計リセット（管理者のみ）

### モニタリング
- リアルタイム トークン・費用表示（`SHOW_TOKEN_INFO=true`時）
- 応答時間（MM:SS）・文字数
- 累積統計（起動中のメモリ管理）

## 🚀 セットアップ
### 必要要件
- Python 3.10以上推奨
- Discord Bot Token
- OpenAI API Key

### インストール手順
1) 依存インストール
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```
2) 環境変数の設定
```bash
cp .env.template .env
# .env を編集して以下を設定
# DISCORD_TOKEN=...
# OPENAI_API_KEY=...
# ALLOWED_CHANNEL_IDS=1439256118537752606   # カンマ区切り可
# SHOW_TOKEN_INFO=true
# EXCHANGE_RATE=150
```
3) 起動
```bash
python bot.py
```
4) 動作確認
- 許可チャンネルで通常メッセージ → AI応答
- `!stats`, `!stats detail`, `!stats cost`

## ⚙️ 環境変数
| 変数名 | 必須 | 説明 | デフォルト |
|---|---|---|---|
| DISCORD_TOKEN | ✅ | Discord Bot Token | - |
| OPENAI_API_KEY | ✅ | OpenAI API Key | - |
| ALLOWED_CHANNEL_IDS | ❌ | 許可チャンネルID（カンマ区切り） | 未設定＝全許可 |
| SHOW_TOKEN_INFO | ❌ | トークン情報表示 | true |
| EXCHANGE_RATE | ❌ | 為替レート(USD→JPY) | 150 |

## 📊 使い方
### チャンネルで質問
```
あなた: SIADHについて教えてください
Bot: ...（回答）
=========
⏱️ 時間: 00:07 | 文字数: 512
💡 トークン: ⬆️56 + ⬇️186 = 242
💰 費用: $0.0001 (¥0.018)
```
### 統計確認
```
!stats
```
Embedで基本統計を表示します。

## 🛠️ トラブルシューティング
- Botが反応しない
  - チャンネル制限の設定確認（`ALLOWED_CHANNEL_IDS`）
  - Developer PortalでMessage Content IntentがONか
  - `bot.log`を確認
- APIエラー
  - `OPENAI_API_KEY`有効性/残高
  - ネットワーク確認

## 📈 今後の予定
- Phase 2: AIペルソナ（Dr.R / アンナ / トミー）
- Phase 3: Local LLM（コスト削減・オフライン）
- Phase 4-6: RAG・24h/運用自動化

## 📝 ライセンス
MIT License

## 👥 コントリビューション
Pull Request歓迎

## 📧 お問い合わせ
（連絡先をここに記載）

# 医師国家試験 勉強会用 Discord Bot（Phase 1）

Discordサーバーで医師国家試験の勉強を支援するBotです。Phase 1では起動・基本スラッシュコマンド・最低限の構成を提供します。

## 必要条件
- Python 3.10以上を推奨
- Discord Botトークンを取得済み（Botはサーバーに招待済み）
- Privileged Gateway Intents を全てON（特に Message Content）

## セットアップ
1. 依存パッケージのインストール
   ```bash
   pip install -r requirements.txt
   ```
2. 環境変数の設定（推奨: .env を利用）
   - `.env.template` をコピーして `.env` を作成し、`DISCORD_TOKEN` を設定してください。
   - もしくはシェルで直接 `DISCORD_TOKEN` をエクスポートしてください。

   ```bash
   # .env を使う場合（python-dotenvにより自動読み込み）
   cp .env.template .env
   # .env を編集して DISCORD_TOKEN=... を設定
   ```

## 実行
```bash
python bot.py
```

起動後、`/ping` コマンドで応答を確認できます。

## ディレクトリ構成
```
bot.py
requirements.txt
.env.template
.gitignore
README.md
config/
personas/
utils/
```

`config/`, `personas/`, `utils/` はPhase 1では空です（.gitkeepを同梱）。

## トラブルシューティング
- コマンドが表示されない/同期されない:
  - 初回は数分かかる場合があります。
  - Botがサーバーに招待されているか、必要な権限があるかを確認してください。
  - IntentsがONになっているかを確認してください（特にMessage Content）。
- `DISCORD_TOKEN` 未設定エラー:
  - `.env` または環境変数が正しく設定されているか確認してください。


