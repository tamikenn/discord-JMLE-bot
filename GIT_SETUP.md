# GIT SETUP

## 初期化と初回コミット
```bash
git init
git add .
git commit -m "feat: Initial commit - Phase 1 complete"
```

## GitHub接続
```bash
git remote add origin https://github.com/yourusername/discord-medical-study-bot.git
git branch -M main
git push -u origin main
```

## ブランチ戦略（例）
- main: 安定版
- develop: 開発
- feature/*: 機能開発

## コミット規約（例）
- feat: 新機能
- fix: バグ修正
- docs: ドキュメント
- style: フォーマット
- refactor: リファクタリング
- test: テスト
- chore: その他

### 例
```bash
git commit -m "feat: Add AI persona support"
git commit -m "fix: Resolve token calculation error"
git commit -m "docs: Update README with new features"
```


