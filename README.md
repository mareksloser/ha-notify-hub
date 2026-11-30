# Notify Hub – jedna notifikační služba pro Home Assistant

Automatizace posílají zprávu jen s **tématem** a **prioritou**. Komu a na které zařízení dorazí, se nastavuje v panelu **Notify Hub** v postranním menu: příjemci (Marek, Stáňa…) → jejich zařízení (telefon, hodinky, PC, TV, Telegram…) → pravidla.

Vyměníš telefon? Změníš ho na jednom místě a všechny automatizace jedou dál.

## Instalace

**HACS:** HACS → tři tečky → *Custom repositories* → URL tohoto repa, kategorie *Integration* → nainstalovat → restart HA.

**Ručně:** zkopíruj `custom_components/notify_hub` do `/config/custom_components/` a restartuj HA.

Pak *Nastavení → Zařízení a služby → Přidat integraci → Notify Hub*. V menu se objeví panel **Notify Hub** (jen pro administrátory). Při prvním spuštění se z každé osoby v HA (`person.*`) vytvoří příjemce – stačí mu přidat zařízení.

## Použití v automatizaci

```yaml
action: notify_hub.send
data:
  topic: benzin                 # ID tématu z panelu
  title: "Benzín zlevnil: 41,90 Kč"
  message: "Tank ONO Kralupy (4,2 km)"
  # volitelné:
  priority: high                # low | normal | high | critical – přebije téma
  to: [marek]                   # jen vybraným příjemcům (přebije i „Nikdy“ v matici)
  tag: benzin                   # nová zpráva nahradí starou, omezení četnosti per tag
  data:                         # předá se companion appce (actions, url, image…)
    clickAction: /lovelace/benzin
```

Akce vrací odpověď (`response_variable`) s výsledkem pro každé zařízení.

Kde UI nabízí notify entitu, jde vybrat i **`notify.domov`** – pošle zprávu jako téma *Obecné*.

## Jak se rozhoduje

1. **Téma** určí příjemce: *Vždy / Jen doma / Jen pryč / Nikdy* (podle `person.*`).
2. **Ztlumený příjemce** nedostane nic kromě kritických zpráv.
3. Každé **zařízení** má minimální prioritu, podmínku (vždy / doma / pryč / entita zapnutá), tiché hodiny a vypnutá témata.
4. V tichých hodinách se zpráva podle tématu **odloží do konce tichých hodin**, zahodí, nebo pošle hned.
5. **Omezení četnosti** tématu: nejvýš 1 zpráva za N minut (zvlášť pro každý `tag`).
6. **Kritická** priorita projde vždy – přes ztlumení, tiché hodiny i omezení.

Priorita se překládá podle platformy zařízení:

| | nízká | běžná | vysoká | kritická |
|---|---|---|---|---|
| Android | kanál „Notify Hub – nízká“ | kanál „Notify Hub“ | kanál „– vysoká“, `priority: high`, `ttl: 0` | `channel: alarm_stream` |
| iOS | `passive` | `active` | `time-sensitive` | `critical` + zvuk |
| jiné | jen text | | | |

Kanály na Androidu si můžeš doladit (zvuk, vibrace) v nastavení companion appky.

## Entity

| Entita | |
|---|---|
| `notify.domov` | odeslání přes hub (téma Obecné) |
| `switch.notify_hub_ztlumit_<příjemce>` | ztlumení příjemce – hodí se do automatizace „spánek“ |
| `sensor.notify_hub_posledni_zprava` | čas poslední zprávy, atributy: titulek, téma, komu odešla |
| `sensor.notify_hub_odlozene_zpravy` | počet zpráv čekajících na konec tichých hodin |

Při každé zprávě se vystřelí událost `notify_hub_sent`.

## Historie

Záložka **Historie** ukazuje u každé zprávy, na které zařízení dorazila a proč jinam ne („priorita nízká < vysoká“, „Stáňa je pryč“, „tiché hodiny → do 07:00“…). Uchovává se posledních 150 zpráv.

## Testy

```bash
python3 -m pytest tests/test_router.py          # logika směrování, bez HA
pip install pytest-homeassistant-custom-component
python3 -m pytest                                # vč. integračních testů proti HA
```
