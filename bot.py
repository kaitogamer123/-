import configparser
import cloudscraper
import telebot
import time
import threading
import json
from bs4 import BeautifulSoup

# Константы
CONFIG_FILE = 'config.ini'
TG_ID = 7899153362
CHECK_INTERVAL = 60  # Интервал проверки чата
RAISE_INTERVAL = 3600  # Интервал поднятия (1 час)


class FunPayBot:
    def __init__(self):
        print(f"[{time.strftime('%H:%M:%S')}] --- ЗАПУСК БОТА ---")
        self.load_config()

        # Создаем сессию для обхода Cloudflare
        self.session = cloudscraper.create_scraper()
        self.session.cookies.set("golden_key", self.golden_key)
        self.session.headers.update({
            "User-Agent": self.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "ru-RU,ru;q=0.8,en-US;q=0.5,en;q=0.3",
            "Referer": "https://funpay.com",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1"
        })

        # Настраиваем Telegram
        self.tg_bot = telebot.TeleBot(self.tg_token)
        self.last_raise_time = 0
        self.chat_map = {}
        self.replied_chats = set()

        # Проверяем авторизацию
        self.my_username = self.get_my_username()
        print(f"[*] Бот авторизован как: {self.my_username}")

        # --- Команды Telegram ---
        @self.tg_bot.message_handler(commands=['start', 'reload', 'raise'])
        def handle_commands(message):
            if message.from_user.id != TG_ID: return
            print(f"[TG] Получена команда: {message.text}")

            if message.text == '/reload':
                self.load_config()
                self.tg_bot.send_message(TG_ID, "✅ Конфиг обновлен!")
                print("[!] Конфиг перезагружен.")
            elif message.text == '/raise':
                self.raise_lots()
            else:
                markup = telebot.types.ReplyKeyboardMarkup(resize_keyboard=True)
                markup.add('/reload', '/raise')
                self.tg_bot.send_message(TG_ID, f"Бот активен. Пользователь: {self.my_username}", reply_markup=markup)

        # --- Ответ на сообщение (Reply) ---
        @self.tg_bot.message_handler(func=lambda m: m.reply_to_message is not None)
        def reply_to_funpay(message):
            if message.from_user.id != TG_ID: return
            orig_msg_id = message.reply_to_message.message_id
            if orig_msg_id in self.chat_map:
                chat_id = self.chat_map[orig_msg_id]
                print(f"[Чат] Отправка ответа в чат {chat_id}...")
                if self.send_funpay_msg(chat_id, message.text):
                    self.tg_bot.send_message(TG_ID, "✅ Отправлено на FunPay")
                    print("[+] Сообщение успешно отправлено.")
                else:
                    print("[-] Не удалось отправить сообщение.")

    def load_config(self):
        config = configparser.ConfigParser()
        config.read(CONFIG_FILE, encoding='utf-8')
        self.golden_key = config['FunPay']['golden_key']
        self.user_agent = config['FunPay']['user_agent']
        self.tg_token = config['Telegram']['token']
        print("[!] Файл настроек прочитан.")

    def get_my_username(self):
        try:
            # ИСПРАВЛЕНО: добавлена косая черта /
            res = self.session.get("https://funpay.com", timeout=15)
            soup = BeautifulSoup(res.text, 'html.parser')
            user_menu = soup.find('a', class_='dropdown-toggle')
            if user_menu:
                name_tag = user_menu.find('span', class_='hidden-xs')
                if name_tag: return name_tag.text.strip()
            mobile_name = soup.find('div', class_='user-link-name')
            if mobile_name: return mobile_name.text.strip()
            return "Авторизован"
        except Exception as e:
            print(f"[-] Ошибка получения ника: {e}")
            return "Unknown"

    def send_funpay_msg(self, node_id, text):
        try:
            # ИСПРАВЛЕНО: добавлена косая черта /
            res = self.session.get(f"https://funpay.com/?node={node_id}", timeout=10)
            soup = BeautifulSoup(res.text, 'html.parser')
            app_conf_raw = soup.find('body').get('data-app-conf')
            if not app_conf_raw: return False
            app_conf = json.loads(app_conf_raw)
            csrf = app_conf.get('csrf-token')

            payload = {
                'request': json.dumps({'action': 'chat_message', 'data': {'node': node_id, 'content': text}}),
                'csrf_token': csrf
            }
            # ИСПРАВЛЕНО: добавлена косая черта /
            response = self.session.post("https://funpay.com/", data=payload, timeout=10)
            return response.status_code == 200
        except Exception as e:
            print(f"[-] Ошибка отправки: {e}")
            return False

    def raise_lots(self):
        print(f"[{time.strftime('%H:%M:%S')}] Попытка поднятия лотов...")
        try:
            # ИСПРАВЛЕНО: добавлена косая черта /
            res = self.session.post("https://funpay.com", data={'game_id': 'all', 'node_id': 'all'}, timeout=15)
            if res.status_code == 200:
                print("[+] Сайт подтвердил поднятие!")
                self.tg_bot.send_message(TG_ID, "🚀 Лоты подняты!")
            else:
                print(f"[-] Отказ сайта (код {res.status_code}). Возможно, КД.")
        except Exception as e:
            print(f"[-] Ошибка запроса на поднятие: {e}")

    def check_chat(self):
        try:
            res = self.session.get("https://funpay.com", timeout=15)

            if len(res.text) < 2000:
                print(f"[{time.strftime('%H:%M:%S')}] [-] Сайт отдал слишком мало данных. Проверь golden_key!")
                return

            soup = BeautifulSoup(res.text, 'html.parser')

            # Ищем любые ссылки, у которых есть атрибут data-id (это и есть чаты)
            items = soup.find_all('a', attrs={'data-id': True})

            if not items:
                print(
                    f"[{time.strftime('%H:%M:%S')}] [-] Все еще 0 чатов. Похоже, сайт заблокировал доступ или сменил верстку.")
                return

            # ЛОГ для отладки
            # print(f"[{time.strftime('%H:%M:%S')}] Вижу элементов с ID: {len(items)}")

            for chat in items:
                # Проверяем на "непрочитанность" через наличие слова unread в любом месте классов
                classes = chat.get('class', [])
                if not any('unread' in c for c in classes):
                    continue

                # Ищем имя пользователя (обычно в media-user-name или просто в тексте)
                user_tag = chat.find('div', class_='media-user-name') or chat.find('div', class_='contact-item-name')
                user_name = user_tag.text.strip() if user_tag else "Неизвестный"

                # Ищем текст сообщения
                msg_div = chat.find('div', class_='chat-list-item-msg') or chat.find('div', class_='last-msg')
                full_text = msg_div.get_text(strip=True) if msg_div else "Текст не найден"

                node_id = chat.get('data-id')

                # Проверяем, не наше ли это сообщение (если имя автора есть в тексте)
                if self.my_username not in full_text[:len(self.my_username) + 2]:
                    print(f"[{time.strftime('%H:%M:%S')}] [!] НОВОЕ СООБЩЕНИЕ ОТ {user_name}")
                    msg = self.tg_bot.send_message(TG_ID, f"👤 *{user_name}*:\n{full_text}", parse_mode="Markdown")
                    self.chat_map[msg.message_id] = node_id

        except Exception as e:
            print(f"[{time.strftime('%H:%M:%S')}] [-] Ошибка: {e}")


# Запуск

bot = FunPayBot()


def run_tg():
    print("[*] Связь с Telegram установлена.")
    bot.tg_bot.remove_webhook()
    bot.tg_bot.polling(none_stop=True, skip_pending=True)


threading.Thread(target=run_tg, daemon=True).start()

print("--- Бот запущен и мониторит сайт ---")
while True:
    now = time.time()
    bot.check_chat()
    if now - bot.last_raise_time >= RAISE_INTERVAL:
        bot.raise_lots()
        bot.last_raise_time = now
    time.sleep(CHECK_INTERVAL)
