import json, os, time, urllib.error, urllib.parse, urllib.request
API = "https://ru.wikisource.org/w/api.php"
NAMES = ["Ворона и Лисица", "Стрекоза и Муравей", "Лебедь, Щука и Рак", "Мартышка и Очки",
         "Слон и Моська", "Квартет", "Свинья под Дубом", "Кот и Повар", "Ларчик",
         "Тришкин кафтан", "Петух и Жемчужное Зерно", "Кукушка и Петух",
         "Демьянова уха", "Зеркало и Обезьяна", "Волк на псарне", "Мышь и Крыса"]
def get(params):
    params["format"] = "json"
    req = urllib.request.Request(API + "?" + urllib.parse.urlencode(params),
        headers={"User-Agent": "QuantareonGhostLibrary/1.0 (https://quantareon.com; one-off text fetch) python-urllib"})
    for i in range(6):
        try:
            time.sleep(3)
            return json.load(urllib.request.urlopen(req, timeout=30))
        except urllib.error.HTTPError as e:
            print("retry", e.code, params.get("srsearch") or params.get("page"))
            time.sleep(15 * (i + 1))
    raise SystemExit("gave up")
os.makedirs("ghost-voice/fables", exist_ok=True)
report = {}
for n in NAMES:
    s = get({"action": "query", "list": "search", "srsearch": n + " Крылов", "srlimit": 15})
    titles = [r["title"] for r in s["query"]["search"]]
    pick = next((t for t in titles if t.startswith(n) and "Крылов" in t and "/ДО" not in t), None) \
        or next((t for t in titles if t.startswith(n) and "Крылов" in t), None)
    report[n] = {"candidates": titles, "pick": pick}
    if not pick:
        continue
    p = get({"action": "parse", "page": pick, "prop": "wikitext", "redirects": 1})
    text = p["parse"]["wikitext"]["*"]
    with open("ghost-voice/fables/" + n.replace(",", "").replace(" ", "_") + ".txt", "w", encoding="utf-8") as f:
        f.write(pick + "\n\n" + text)
with open("ghost-voice/fables/report.json", "w", encoding="utf-8") as f:
    json.dump(report, f, ensure_ascii=False, indent=1)
