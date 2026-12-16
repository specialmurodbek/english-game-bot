# English Game Bot — Classroom Edition

A Telegram bot for a single-phone classroom English game. The host controls the game from one private Telegram chat; classmates play together in the classroom and do not need individual bot accounts.

## Deploy on Render
1. Create a Render Web Service from this repository.
2. Set environment variables: BOT_TOKEN, CLASS_PIN, WEBHOOK_SECRET.
3. After deployment, set the Telegram webhook to:
   https://api.telegram.org/botYOUR_TOKEN/setWebhook?url=https://YOUR-RENDER-SERVICE.onrender.com/hook&secret_token=YOUR_WEBHOOK_SECRET
4. Open the bot, send /start, and enter the class PIN.
5. Use /menu to open the controls.

## Controls
- /add RED 10 — add 10 points to Red (also BLUE, GREEN, YELLOW)
- /reset — reset all team scores
- /menu — show game menu

## 25-minute lesson plan
- Introduction and team setup: 2 min
- Don't Say YES or NO: 4 min
- Mime Challenge: 5 min
- Last Letter: 5 min
- Fast Answer: 5 min
- Super Final: 4 min

Teams: Red, Blue, Green, Yellow (about 7–8 learners each).

## Important
This is an initial classroom edition. SQLite data on a free Render web service may be lost when the instance is replaced or redeployed. Add persistent storage before relying on long-term scores. Never commit the Telegram bot token.
