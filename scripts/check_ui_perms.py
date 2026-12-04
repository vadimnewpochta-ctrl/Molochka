"""Проверка скрытия элементов управления в интерфейсе по правам роли."""
import re
import urllib.error
import urllib.parse
import urllib.request
import http.cookiejar

BASE = "http://127.0.0.1:8000"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar), NoRedirect())

    def get(self, path):
        try:
            with self.opener.open(BASE + path, timeout=20) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")

    def login(self, login, password):
        data = urllib.parse.urlencode({"username": login, "password": password}).encode()
        req = urllib.request.Request(BASE + "/ui/login", data=data, method="POST")
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        try:
            self.opener.open(req, timeout=20)
        except urllib.error.HTTPError:
            pass


def presence(body, needle):
    return bool(re.search(re.escape(needle), body))


CHECKS = [
    # (роль, страница, элемент, должен_присутствовать)
    ("accountant", "/ui/receiving", "Карточка прибытия", False),
    ("accountant", "/ui/receiving", "Режим просмотра", True),
    ("accountant", "/ui/suppliers", "Новый поставщик", False),
    ("accountant", "/ui/suppliers", "Режим просмотра", True),
    ("accountant", "/ui/economics", "Новая запись", True),
    ("accountant", "/ui/lab", "Рассчитать сорт и стоимость", False),
    ("receiver", "/ui/receiving", "Карточка прибытия", True),
    ("receiver", "/ui/suppliers", "Новый поставщик", False),
    ("receiver", "/ui/reports", "", None),
    ("economist", "/ui/suppliers", "Новый поставщик", True),
    ("economist", "/ui/lab", "Изменить сорт", True),
    ("lab", "/ui/lab", "Рассчитать сорт и стоимость", True),
    ("lab", "/ui/lab", "Изменить сорт", False),
    ("manager", "/ui/economics", "Новая запись", False),
    ("manager", "/ui/users", "Новый пользователь", False),
    ("admin", "/ui/users", "Новый пользователь", True),
    ("admin", "/ui/receiving", "Карточка прибытия", True),
    ("admin", "/ui/suppliers", "Новый поставщик", True),
    ("manager", "/ui/integrations", "Повторить", False),
]

ROLES = {"admin": "admin123", "receiver": "demo12345", "lab": "demo12345",
         "economist": "demo12345", "accountant": "demo12345", "manager": "demo12345"}


def main():
    clients = {}
    for login, password in ROLES.items():
        c = Client()
        c.login(login, password)
        clients[login] = c

    problems = 0
    for role, path, needle, expected in CHECKS:
        status, body = clients[role].get(path)
        if needle == "":
            print(f"{role:<11} {path:<20} код {status}")
            continue
        found = presence(body, needle)
        ok = found == expected
        problems += 0 if ok else 1
        mark = "OK" if ok else "ОШИБКА"
        print(f"{role:<11} {path:<20} «{needle[:32]}»: {'есть' if found else 'нет'} "
              f"(ожидалось {'есть' if expected else 'нет'}) — {mark}")
    print("\nВсего проблем:", problems)


if __name__ == "__main__":
    main()
