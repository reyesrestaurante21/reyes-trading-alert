import os
import urllib.request
import urllib.parse
import json

def main():
    token = os.environ["TELEGRAM_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    message = (
        "🟢 REYES TRADING ALERT\n"
        "Conexión con Telegram establecida correctamente.\n"
        "Este es un mensaje de prueba; todavía no es una señal de operación."
    )
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": message}).encode()
    request = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(request, timeout=20) as response:
        result = json.loads(response.read().decode())
    if not result.get("ok"):
        raise RuntimeError("Telegram no confirmó el envío.")
    print("Mensaje de prueba enviado correctamente.")

if __name__ == "__main__":
    main()
