import os
import urllib.request
import urllib.parse

token = os.environ["TELEGRAM_BOT_TOKEN"]
chat_id = os.environ["TELEGRAM_CHANNEL"]

url = f"https://api.telegram.org/bot{token}/sendMessage"

data = urllib.parse.urlencode({
    "chat_id": chat_id,
    "text": "🤖 تست موفق بود! ربات می‌تواند در کانال پیام بفرستد."
}).encode()

urllib.request.urlopen(url, data=data, timeout=30)

print("Message sent successfully!")
