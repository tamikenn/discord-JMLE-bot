# OPERATIONS

運用マニュアル（起動/停止・ログ・トラブルシュート）

## 起動/停止
```bash
# 起動（推奨: 仮想環境）
source .venv/bin/activate
nohup python bot.py > bot.log 2>&1 &

# 停止
pkill -f "python bot.py" || true
```

## ログ確認
```bash
tail -n 200 -f bot.log
```

## 主要設定（.env）
- DISCORD_TOKEN
- OPENAI_API_KEY
- ALLOWED_CHANNEL_IDS（カンマ区切り。未設定なら全チャンネル許可）
- SHOW_TOKEN_INFO（true/false）
- EXCHANGE_RATE（USD→JPY）

## よくある質問
- コマンドが動かない
  - 許可チャンネルか、`!stats`等のプレフィックスで送信しているか
  - `on_message`内でコマンド優先処理を実装済み
- スレッドで反応しない/してしまう
  - 親チャンネルIDが許可されているか確認
- 重複返信
  - 単一インスタンスを維持（本Botはロックで多重起動防止）
  - 短期デデュープ（10秒）あり


