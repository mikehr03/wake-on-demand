"use strict";
// wake-on-demand dashboard – plain JS, no build step.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const SERVER_FIELDS = ["broadcast", "wake_port", "wake_packets", "wake_packet_interval", "timeout", "check_interval", "wake_cooldown", "reachable_cache_seconds"];
const NUMERIC = new Set(SERVER_FIELDS.filter((f) => f !== "broadcast"));

// ---------------------------------------------------------------- i18n ----
// English text is the key; DE maps it to German. {name} are placeholders.
const DE = {
  // static page
  "Sign in to the dashboard.": "Am Dashboard anmelden.",
  "Password": "Passwort",
  "Sign in": "Anmelden",
  "Sign out": "Abmelden",
  "Signed out.": "Abgemeldet.",
  "Overview": "Übersicht",
  "Servers": "Server",
  "Menu": "Menü",
  "Appearance": "Darstellung",
  "is awake": "ist wach",
  "is asleep": "schläft",
  "is waking up": "wird geweckt",
  "is going to sleep": "geht schlafen",
  "last 24 h": "letzte 24 Std.",
  "last 7 days": "letzte 7 Tage",
  "average, 7 days": "Schnitt, 7 Tage",
  "requests, 24 h": "Anfragen, 24 Std.",
  "Good": "Gut",
  "Check": "Prüfen",
  "Boot time": "Bootzeit",
  "Unknown hosts": "Unbekannte Hosts",
  "Discard": "Verwerfen",
  "Save": "Speichern",
  "Unsaved changes": "Ungespeicherte Änderungen",
  "Discard unsaved changes?": "Ungespeicherte Änderungen verwerfen?",
  "1 change": "1 Änderung",
  "was {v}": "bisher {v}",
  "empty": "leer",
  "{n} changes": "{n} Änderungen",
  "History": "Verlauf",
  "Logs": "Logs",
  "Settings": "Einstellungen",
  "Auto": "Auto",
  "Light": "Hell",
  "Dark": "Dunkel",
  "Top wake triggers": "Häufigste Weck-Auslöser",
  "(last 7 days)": "(letzte 7 Tage)",
  "Requests that woke a server. Background polling from apps shows up here – ignore it with one click.":
    "Anfragen, die einen Server geweckt haben. Hintergrund-Abfragen von Apps tauchen hier auf – mit einem Klick ignorieren.",
  "All events": "Alle Ereignisse",
  "Wakes": "Wakes",
  "Suppressed": "Unterdrückt",
  "Rejected hosts": "Abgelehnte Hosts",
  "Config changes": "Config-Änderungen",
  "All services": "Alle Services",
  "Refresh": "Aktualisieren",
  "Load more": "Mehr laden",
  "Filter…": "Filtern…",
  "All levels": "Alle Level",
  "Info and above": "Info und höher",
  "Warnings and errors": "Warnungen und Fehler",
  "Follow": "Mitlaufen",
  "Clear view": "Ansicht leeren",
  "+ Add server": "+ Server hinzufügen",
  "Ignore rules": "Ignore-Regeln",
  "Requests matching these never wake a server. One per line.": "Passende Anfragen wecken nie einen Server. Eine Regel pro Zeile.",
  "Path prefixes": "Pfad-Präfixe",
  "User-Agent contains": "User-Agent enthält",
  "Discard changes": "Änderungen verwerfen",
  "Save & apply": "Speichern & übernehmen",
  "Server": "Server",
  "Remove server": "Server entfernen",
  "Key": "Schlüssel",
  "Name": "Name",
  "MAC address": "MAC-Adresse",
  "IP address": "IP-Adresse",
  "Advanced": "Erweitert",
  "Broadcast": "Broadcast",
  "Wake port": "Wake-Port",
  "Packets per wake": "Pakete pro Wake",
  "Packet interval (s)": "Paket-Abstand (s)",
  "Timeout (s)": "Timeout (s)",
  "Check interval (s)": "Prüf-Intervall (s)",
  "Wake cooldown (s)": "Wake-Cooldown (s)",
  "\"Is up\" cache (s)": "„Ist an“-Cache (s)",
  "Services": "Services",
  "Port": "Port",
  "Hostnames (comma separated)": "Hostnamen (kommagetrennt)",
  "+ Add service": "+ Service hinzufügen",
  "Remove": "Entfernen",
  // dynamic
  "Login required": "Anmeldung erforderlich",
  "Wrong password": "Falsches Passwort",
  "Too many attempts – try again in a few minutes.": "Zu viele Versuche – bitte in ein paar Minuten erneut versuchen.",
  "The dashboard is disabled. Set DASHBOARD_PASSWORD to enable it.": "Das Dashboard ist deaktiviert. Setze DASHBOARD_PASSWORD, um es zu aktivieren.",
  "{n}s ago": "vor {n} s",
  "{n} min ago": "vor {n} Min.",
  "{n} h ago": "vor {n} Std.",
  "{n} d ago": "vor {n} Tagen",
  "Wake history is kept in memory only (data folder not writable) and is lost on restart. Mount the config folder writable – see README.":
    "Der Wake-Verlauf liegt nur im Speicher (Datenordner nicht beschreibbar) und geht beim Neustart verloren. Mounte /data beschreibbar – siehe README.",
  "The config file is read-only, so settings can't be saved from here. Mount it without <code>:ro</code>.":
    "Die Config-Datei ist schreibgeschützt, Einstellungen können hier nicht gespeichert werden. Mounte sie ohne <code>:ro</code>.",
  "The config file is read-only – mount it without <code>:ro</code> to save changes here.":
    "Die Config-Datei ist schreibgeschützt – mounte sie ohne <code>:ro</code>, um hier zu speichern.",
  "Wakes (24 h)": "Wakes (24 Std.)",
  "Wakes (7 days)": "Wakes (7 Tage)",
  "Avg. boot time (7 days)": "Ø Bootzeit (7 Tage)",
  "Timeouts (7 days)": "Timeouts (7 Tage)",
  "Suppressed requests (24 h)": "Unterdrückte Anfragen (24 Std.)",
  "Unknown hosts (24 h)": "Unbekannte Hosts (24 Std.)",
  "Service": "Service",
  "Path": "Pfad",
  "User-Agent": "User-Agent",
  "No wakes recorded yet.": "Noch keine Wakes aufgezeichnet.",
  "Waking…": "Wird geweckt…",
  "Awake": "Wach",
  "Asleep": "Schläft",
  "never": "nie",
  "up after {n}s": "an nach {n} s",
  "timeout": "Timeout",
  "in progress": "läuft",
  "no hostname": "kein Hostname",
  "up": "an",
  "down": "aus",
  "Wake now": "Jetzt wecken",
  "Last wake": "Letzter Wake",
  "Cooldown": "Cooldown",
  "{n}s left (no new packets)": "noch {n} s (keine neuen Pakete)",
  "Waiting": "Wartend",
  "{n} request(s) held": "{n} Anfrage(n) gehalten",
  "Wake started": "Wake gestartet",
  "Ignore path": "Pfad ignorieren",
  "Ignore UA": "UA ignorieren",
  "Add path prefix to ignore rules": "Pfad-Präfix zu den Ignore-Regeln hinzufügen",
  "Add User-Agent to ignore rules": "User-Agent zu den Ignore-Regeln hinzufügen",
  "Ignore requests whose User-Agent contains:": "Anfragen ignorieren, deren User-Agent enthält:",
  "Ignore requests whose path starts with:": "Anfragen ignorieren, deren Pfad beginnt mit:",
  "Ignore rule added and applied": "Ignore-Regel hinzugefügt und übernommen",
  "Time": "Zeit",
  "Event": "Ereignis",
  "Request": "Anfrage",
  "Details": "Details",
  "No events.": "Keine Ereignisse.",
  "woke in {n}s": "geweckt in {n} s",
  "timeout after {n}s": "Timeout nach {n} s",
  "waking": "weckt",
  "via {source}": "über {source}",
  "client {ip}": "Client {ip}",
  "proxy {ip}": "Proxy {ip}",
  "suppressed": "unterdrückt",
  "rule: {rule}": "Regel: {rule}",
  "last {ago}": "zuletzt {ago}",
  "unknown host": "unbekannter Host",
  "from proxy {ip}": "von Proxy {ip}",
  "config": "Config",
  "request": "Anfrage",
  "dashboard": "Dashboard",
  "check": "check",
  "No log lines yet.": "Noch keine Log-Zeilen.",
  "New server": "Neuer Server",
  "At least one server is required": "Mindestens ein Server ist nötig",
  "Remove this server and its services?": "Diesen Server samt Services entfernen?",
  "Server key \"{key}\" is used twice": "Server-Schlüssel „{key}“ ist doppelt vergeben",
  "Saved and applied – no restart needed": "Gespeichert und übernommen – kein Neustart nötig",
  // QoL additions
  "Form": "Formular",
  "YAML": "YAML",
  "Show a waiting page to browsers while a server wakes": "Browsern beim Aufwecken eine Warteseite zeigen",
  "Browsers get a page that reloads itself until the service is up, instead of a blank page that loads for minutes. Apps keep the old behaviour (the request is held).":
    "Browser bekommen eine Seite, die sich selbst neu lädt, bis der Service da ist – statt einer leeren Seite, die minutenlang lädt. Apps behalten das bisherige Verhalten (die Anfrage wird gehalten).",
  "Proxy names": "Proxy-Namen",
  "Name the reverse proxies that ask wake-on-demand, so the history shows where a request came from. One per line:":
    "Benenne die Reverse Proxys, die wake-on-demand fragen – dann zeigt der Verlauf, woher eine Anfrage kam. Eine pro Zeile:",
  "Notifications": "Benachrichtigungen",
  "Wake started": "Wake gestartet",
  "Server is up": "Server ist wach",
  "Server did not wake": "Server ist nicht aufgewacht",
  "Unknown host": "Unbekannter Host",
  "Language": "Sprache",
  "Type": "Typ",
  "URL": "URL",
  "Token (optional)": "Token (optional)",
  "ntfy: topic URL, e.g. https://ntfy.sh/my-topic · Gotify: server URL + app token · Discord: webhook URL · Webhook: any URL that accepts JSON (e.g. a Home Assistant webhook).":
    "ntfy: Topic-URL, z. B. https://ntfy.sh/mein-topic · Gotify: Server-URL + App-Token · Discord: Webhook-URL · Webhook: jede URL, die JSON annimmt (z. B. ein Home-Assistant-Webhook).",
  "+ Add target": "+ Ziel hinzufügen",
  "Send test notification": "Test-Benachrichtigung senden",
  "Sending…": "Sende…",
  "Test notification sent": "Test-Benachrichtigung gesendet",
  "failed": "fehlgeschlagen",
  "Test": "Testen",
  "Sends one magic packet and checks the service ports": "Sendet ein Magic Packet und prüft die Service-Ports",
  "Testing…": "Teste…",
  "Magic packet sent.": "Magic Packet gesendet.",
  "Packet error: {e}": "Paket-Fehler: {e}",
  "No services to check.": "Keine Services zum Prüfen.",
  "Quiet hours": "Ruhezeiten",
  "No automatic wakes in this time window (server time). \"Wake now\" in the dashboard still works.":
    "In diesem Zeitfenster keine automatischen Wakes (Serverzeit). „Jetzt wecken“ im Dashboard geht trotzdem.",
  "Quiet hours active": "Ruhezeit aktiv",
  "The config file as it is on disk, comments included. Saving validates it first. The API token is masked.":
    "Die Config-Datei wie sie auf der Platte liegt, inklusive Kommentaren. Beim Speichern wird sie zuerst geprüft. Der API-Token ist maskiert.",
  "Export": "Exportieren",
  "Import": "Importieren",
  "Imported – check and save": "Importiert – prüfen und speichern",
  "quiet hours": "Ruhezeit",
  // PR3
  "Statistics": "Auswertung",
  "7 days": "7 Tage", "30 days": "30 Tage", "90 days": "90 Tage",
  "Show as table": "Als Tabelle zeigen",
  "History storage": "Verlauf speichern",
  "Retention (days and maximum size) is set under Settings → History storage.": "Aufbewahrung (Tage und maximale Größe) stellst du unter Einstellungen → Verlauf speichern ein.",
  "Everything": "Alles",
  "Suppressed requests": "Unterdrückte Anfragen",
  "Power on/off records": "An/Aus-Einträge",
  "Delete": "Löschen",
  "Sleep": "Schlafen",
  "Power on/off": "An/Aus",
  "Warnings": "Warnungen",
  "Home Assistant": "Home Assistant",
  "Optional. Lets Home Assistant wake a server (e.g. through its Wake-on-LAN switch or a smart plug) or put it to sleep (a script or shell command). Create a long-lived access token in your Home Assistant profile.":
    "Optional. Home Assistant kann dann einen Server wecken (z. B. über den Wake-on-LAN-Schalter oder eine smarte Steckdose) oder schlafen legen (Skript oder Shell-Command). Den langlebigen Zugriffstoken legst du in deinem Home-Assistant-Profil an.",
  "Access token": "Zugriffstoken",
  "Test connection": "Verbindung testen",
  "Home Assistant via MQTT": "Home Assistant über MQTT",
  "Optional. Every server appears in Home Assistant as a device: awake/asleep, last wake, boot time, idle time, next scheduled wake, buttons for wake and sleep, switches for auto-sleep, scheduled wake and quiet hours, a keep-awake number and an event entity for automations. Needs an MQTT broker (e.g. the Mosquitto add-on) and the MQTT integration.":
    "Optional. Jeder Server erscheint in Home Assistant als Gerät: wach/schläft, letzter Wake, Bootzeit, Leerlauf, nächstes geplantes Wecken, Knöpfe für Wecken und Schlafen, Schalter für Auto-Schlaf, geplantes Wecken und Ruhezeiten, eine Wachhalten-Zahl und eine Ereignis-Entität für Automationen. Braucht einen MQTT-Broker (z. B. das Mosquitto-Add-on) und die MQTT-Integration.",
  "Connect to MQTT": "Mit MQTT verbinden",
  "Broker host": "Broker-Host",
  "User": "Benutzer",
  "Discovery prefix": "Discovery-Präfix",
  "Base topic": "Basis-Topic",
  "TLS": "TLS",
  "How long wakes, sleeps and statistics are kept. Oldest entries are deleted first; background polling and on/off records go before wakes. 0 = no limit.":
    "Wie lange Wakes, Schlafphasen und Statistiken aufbewahrt werden. Die ältesten Einträge werden zuerst gelöscht, Hintergrund-Abfragen und An/Aus-Einträge vor Wakes. 0 = keine Grenze.",
  "Keep for (days)": "Aufbewahren (Tage)",
  "Maximum size (MB)": "Maximale Größe (MB)",
  "Server sent to sleep": "Server schlafen gelegt",
  "Sleep failed": "Schlafen fehlgeschlagen",
  "Server is not sleeping": "Server schläft nicht",
  "Quiet hours (one per line)": "Ruhezeiten (eine pro Zeile)",
  "Scheduled wake (one per line)": "Geplantes Wecken (eins pro Zeile)",
  "Quiet hours: no automatic wakes in these windows; \"Wake now\" still works. Days are optional, e.g. mon-fri, sat,sun, weekdays, weekend (German works too: werktags, mo-fr). A window past midnight belongs to the day it starts. Times are server time (TZ).":
    "Ruhezeiten: in diesen Fenstern keine automatischen Wakes, „Jetzt wecken“ geht trotzdem. Tage sind optional, z. B. mo-fr, sa,so, werktags, wochenende (Englisch geht auch: mon-fri, weekend). Ein Fenster über Mitternacht gehört zu dem Tag, an dem es beginnt. Zeiten in Serverzeit (TZ).",
  "Sleep & power": "Schlafen & Strom",
  "Put to sleep via": "Schlafen legen über",
  "– not configured –": "– nicht eingerichtet –",
  "SSH command": "SSH-Befehl",
  "Webhook": "Webhook",
  "Auto-sleep after idle (min)": "Auto-Schlaf nach Leerlauf (Min.)",
  "0 = off": "0 = aus",
  "Warn when awake longer than (h)": "Warnen, wenn länger wach als (Std.)",
  "Depends on (server keys)": "Hängt ab von (Server-Schlüssel)",
  "SSH user": "SSH-Benutzer",
  "SSH port": "SSH-Port",
  "Private key (path in container)": "Privater Schlüssel (Pfad im Container)",
  "Command": "Befehl",
  "Webhook URL": "Webhook-URL",
  "Bearer token (optional)": "Bearer-Token (optional)",
  "Home Assistant service": "Home-Assistant-Dienst",
  "Entity": "Entität",
  "Auto-sleep counts only requests through the proxy (ignore rules don't count), and never sleeps a server while one that depends on it is awake. \"Depends on\": these servers are woken first, e.g. a NAS the media server needs.":
    "Auto-Schlaf zählt nur Anfragen über den Proxy (Ignore-Regeln zählen nicht) und legt nie einen Server schlafen, solange ein Server wach ist, der von ihm abhängt. „Hängt ab von“: diese Server werden zuerst geweckt, z. B. ein NAS, das der Medienserver braucht.",
  "Wake via": "Wecken über",
  "Wake-on-LAN": "Wake-on-LAN",
  "Both": "Beides",
  "Health check": "Healthcheck",
  "Optional HTTP path that must answer before the service counts as up, e.g. /health for Jellyfin":
    "Optionaler HTTP-Pfad, der antworten muss, bevor der Service als wach gilt, z. B. /health bei Jellyfin",
  "Signed in through SSO? Reload": "Über SSO angemeldet? Neu laden",
  "Sleep now": "Jetzt schlafen legen",
  "Keep awake": "Wach halten",
  "1 hour": "1 Stunde", "3 hours": "3 Stunden", "8 hours": "8 Stunden", "Until switched off": "Bis ich es abschalte",
  "Stop keeping awake": "Wachhalten beenden",
  "Kept awake until {t}": "Wach gehalten bis {t}",
  "Kept awake": "Wach gehalten",
  "Awake since": "Wach seit",
  "Auto-sleep": "Auto-Schlaf",
  "in {n} min (idle {i} min)": "in {n} Min. (Leerlauf {i} Min.)",
  "after {n} min idle": "nach {n} Min. Leerlauf",
  "off": "aus",
  "Next scheduled wake": "Nächstes geplantes Wecken",
  "Scheduled wake": "Geplantes Wecken",
  "Depends on": "Hängt ab von",
  "Needed by": "Wird gebraucht von",
  "Not sleeping for {n} h": "Schläft seit {n} Std. nicht",
  "Going to sleep…": "Geht schlafen…",
  "Sleep command sent": "Schlafbefehl gesendet",
  "Put {name} to sleep now?": "{name} jetzt schlafen legen?",
  "Switches": "Schalter",
  "Saved": "Gespeichert",
  "Wakes per day": "Wakes pro Tag",
  "Successful": "Erfolgreich",
  "Timeouts": "Timeouts",
  "Awake hours per day": "Wache Stunden pro Tag",
  "Boot time per wake": "Bootzeit pro Wake",
  "When wakes happen": "Wann geweckt wird",
  "Wake triggers": "Weck-Auslöser",
  "Suppressed requests per day": "Unterdrückte Anfragen pro Tag",
  "{n} wakes": "{n} Wakes",
  "Day": "Tag",
  "No data in this period yet.": "In diesem Zeitraum noch keine Daten.",
  "Awake hours are recorded from now on (every 30 s).": "Wache Stunden werden ab jetzt aufgezeichnet (alle 30 s).",
  "{rows} entries · {size} · oldest {date}": "{rows} Einträge · {size} · ältester {date}",
  "kept {d} days": "{d} Tage aufbewahrt",
  "max. {mb} MB": "max. {mb} MB",
  "no time limit": "ohne Zeitlimit",
  "no size limit": "ohne Größenlimit",
  "Delete these history entries?": "Diese Verlaufseinträge löschen?",
  "{n} entries deleted": "{n} Einträge gelöscht",
  "went to sleep": "schlafen gelegt",
  "sleep failed": "Schlafen fehlgeschlagen",
  "came up": "ist angegangen",
  "went down": "ist ausgegangen",
  "warning": "Warnung",
  "auto": "automatisch",
  "schedule": "Zeitplan",
  "dns": "DNS-Abfrage",
  "prediction": "Vorhersage",
  "homeassistant": "Home Assistant",
  "dependency": "Abhängigkeit",
  "Connected": "Verbunden",
  "MQTT connected": "MQTT verbunden",
  "MQTT not connected": "MQTT nicht verbunden",
  "Install as app": "Als App installieren",
  "Source": "Quelle",
  "Mon": "Mo", "Tue": "Di", "Wed": "Mi", "Thu": "Do", "Fri": "Fr", "Sat": "Sa", "Sun": "So",
  "Sleep is set to Home Assistant – add the Home Assistant URL and token below.": "Schlafen läuft über Home Assistant – trage unten URL und Token von Home Assistant ein.",
  "Password login is off – sign in through your SSO portal.": "Passwort-Login ist aus – melde dich über dein SSO-Portal an.",
  // PR4
  "Export": "Export",
  "CSV for Excel, LibreOffice or your own analysis. Daily values are kept even after the detailed events are deleted.":
    "CSV für Excel, LibreOffice oder eigene Auswertungen. Tageswerte bleiben erhalten, auch wenn die einzelnen Ereignisse schon gelöscht sind.",
  "Daily summary (CSV)": "Tageswerte (CSV)",
  "All events, 90 days (CSV)": "Alle Ereignisse, 90 Tage (CSV)",
  "All events (CSV)": "Alle Ereignisse (CSV)",
  "Show weekly report": "Wochenbericht anzeigen",
  "Boot took unusually long": "Boot dauerte ungewöhnlich lange",
  "Weekly / monthly report": "Wochen-/Monatsbericht",
  "Energy, reports & warnings": "Strom, Berichte & Warnungen",
  "With a Home Assistant power sensor per server (Settings of the server → Energy & automation) the dashboard shows kWh, costs and how much sleeping saved compared with running all the time.":
    "Mit einem Strom-Sensor aus Home Assistant pro Server (beim Server unter „Strom & Automatik“) zeigt das Dashboard kWh, Kosten und wie viel das Schlafen gegenüber Dauerbetrieb spart.",
  "Price per kWh": "Preis pro kWh",
  "Currency": "Währung",
  "Warn when a boot takes (× usual)": "Warnen, wenn ein Boot (× üblich) dauert",
  "0 = off, e.g. 2": "0 = aus, z. B. 2",
  "Weekly report": "Wochenbericht",
  "Monthly report (on the 1st)": "Monatsbericht (am 1.)",
  "Weekday": "Wochentag",
  "Reports go to the notification targets above (tick \"Weekly / monthly report\"): wakes, awake hours, boot time, energy and who woke the servers most.":
    "Berichte gehen an die Benachrichtigungsziele oben (Haken bei „Wochen-/Monatsbericht“): Weckungen, wache Stunden, Bootzeit, Strom und wer die Server am meisten weckt.",
  "Presence": "Anwesenheit",
  "Optional, via Home Assistant. When nobody is home, auto-sleep uses the shorter idle time. When the first person comes home, the listed servers wake up.":
    "Optional, über Home Assistant. Ist niemand zu Hause, nutzt der Auto-Schlaf die kürzere Leerlaufzeit. Kommt die erste Person heim, werden die eingetragenen Server geweckt.",
  "Persons / trackers (one per line)": "Personen / Tracker (eine pro Zeile)",
  "Idle time while nobody is home (min)": "Leerlauf, wenn niemand zu Hause ist (Min.)",
  "0 = same as usual": "0 = wie sonst",
  "Wake on arrival (server keys)": "Beim Heimkommen wecken (Server-Schlüssel)",
  "Earlier versions": "Frühere Versionen",
  "Every save from the dashboard keeps the previous file (the last 50). Compare a version with the current file or restore it.":
    "Jedes Speichern im Dashboard hebt die vorige Datei auf (die letzten 50). Vergleiche eine Version mit der aktuellen Datei oder stelle sie wieder her.",
  "Energy & automation": "Strom & Automatik",
  "Power sensor (Home Assistant)": "Strom-Sensor (Home Assistant)",
  "Counts as awake above (W)": "Gilt als wach über (W)",
  "0 = off, e.g. 25": "0 = aus, z. B. 25",
  "Wake relay URL": "Weck-Relay-URL",
  "Relay token": "Relay-Token",
  "Power sensor: energy, costs and savings in the statistics; with a threshold the server also counts as awake while it boots. Wake relay: another wake-on-demand in the server's network sends the magic packet (for servers in a different VLAN; needs its API token).":
    "Strom-Sensor: Verbrauch, Kosten und Ersparnis in der Auswertung; mit Schwelle gilt der Server auch beim Booten schon als wach. Weck-Relay: ein zweites wake-on-demand im Netz des Servers schickt das Magic Packet (für Server in einem anderen VLAN; braucht dessen API-Token).",
  "Calendar (Home Assistant)": "Kalender (Home Assistant)",
  "Wake before (min)": "Vorher wecken (Min.)",
  "Only events containing": "Nur Termine mit",
  "Backup windows (one per line)": "Backup-Fenster (eins pro Zeile)",
  "Calendar: wakes the server before each event and keeps it awake until the event ends. Backup window: wakes at the start, never sleeps during the window, and goes back to sleep afterwards if nobody used it.":
    "Kalender: weckt den Server vor jedem Termin und hält ihn bis zum Ende wach. Backup-Fenster: weckt zu Beginn, schläft während des Fensters nie und geht danach wieder schlafen, wenn ihn niemand genutzt hat.",
  "Busy checks before sleeping": "Beschäftigt-Prüfung vor dem Schlafen",
  "Auto-sleep asks these first. If one says busy (or fails), it tries again in 5 minutes.":
    "Der Auto-Schlaf fragt diese zuerst. Meldet eine „beschäftigt“ (oder schlägt fehl), wird es in 5 Minuten erneut versucht.",
  "Settings": "Einstellungen",
  "+ Add busy check": "+ Prüfung hinzufügen",
  "Jellyfin (playback, tasks)": "Jellyfin (Wiedergabe, Aufgaben)",
  "Command over SSH (exit 0 = busy)": "Befehl per SSH (Exit 0 = beschäftigt)",
  "Home Assistant entity": "Home-Assistant-Entität",
  "API key": "API-Key",
  "busy when state is": "beschäftigt bei Zustand",
  "Count paused playback": "Pausierte Wiedergabe zählt",
  "Power": "Strom",
  "{w} W · today {kwh} kWh": "{w} W · heute {kwh} kWh",
  "Kept awake by": "Wach gehalten durch",
  "until {t}": "bis {t}",
  "Busy": "Beschäftigt",
  "backup window": "Backup-Fenster",
  "Someone home": "Jemand zu Hause",
  "Nobody home": "Niemand zu Hause",
  "Energy (kWh per day)": "Strom (kWh pro Tag)",
  "Energy in this period": "Strom im Zeitraum",
  "Cost": "Kosten",
  "Saved by sleeping": "Durch Schlafen gespart",
  "Ø power when awake": "Ø Leistung wenn wach",
  "Who wakes the servers": "Wer die Server weckt",
  "App": "App",
  "Client": "Client",
  "Last": "Zuletzt",
  "Energy is recorded once a power sensor is set for a server.": "Strom wird aufgezeichnet, sobald beim Server ein Strom-Sensor eingetragen ist.",
  "Compare": "Vergleichen",
  "Restore": "Wiederherstellen",
  "current": "aktuell",
  "before change": "vor Änderung",
  "settings": "Einstellungen",
  "yaml": "YAML-Editor",
  "Restore this version? The current file is kept as a version too.": "Diese Version wiederherstellen? Die aktuelle Datei bleibt ebenfalls als Version erhalten.",
  "Restored and applied": "Wiederhergestellt und übernommen",
  "No earlier versions yet – they appear after the first save from the dashboard.": "Noch keine früheren Versionen – sie entstehen beim ersten Speichern im Dashboard.",
  "No differences.": "Keine Unterschiede.",
  "Size": "Größe",
  "calendar": "Kalender",
  "presence": "Anwesenheit",
  "backup": "Backup",
  "Only admins can do this": "Nur Admins dürfen das",
  // PR 5
  "Quiet hours don't apply to requests through these proxies": "Ruhezeiten gelten nicht für Anfragen über diese Proxys",
  "…or from these clients (IP or network)": "…oder von diesen Clients (IP oder Netz)",
  "Exceptions to quiet hours (all servers)": "Ausnahmen von den Ruhezeiten (alle Server)",
  "Requests through these proxies still wake": "Anfragen über diese Proxys wecken trotzdem",
  "Requests from these clients still wake": "Anfragen von diesen Clients wecken trotzdem",
  "So quiet hours only apply from outside: e.g. the internal proxy, or your home networks. Proxies: IP, network or a name from the list above. Clients: IP or network, taken from X-Forwarded-For – only reliable if your proxy sets that header itself. A server's own exceptions replace these.": "Damit gelten Ruhezeiten nur von außen: z. B. für den internen Proxy oder deine Heimnetze. Proxys: IP, Netz oder ein Name aus der Liste oben. Clients: IP oder Netz aus X-Forwarded-For – nur verlässlich, wenn dein Proxy diesen Header selbst setzt. Eigene Ausnahmen eines Servers ersetzen diese.",
  "except {list}": "außer {list}",
  "Live updates on": "Live-Updates an",
  "Live updates off – refreshing every 5 s": "Live-Updates aus – Aktualisierung alle 5 s",
  "UPS on battery": "USV im Akkubetrieb",
  "Power cycled via smart plug": "Strom-Zyklus über die Steckdose",
  "since {t}": "seit {t}",
  "no wakes, servers go to sleep after the delay.": "keine Weckvorgänge, die Server schlafen nach der Wartezeit ein.",
  "{app} reached the wake limit: {n} wakes in 24 h – further wakes are suppressed.": "{app} hat das Weck-Limit erreicht: {n} Weckvorgänge in 24 h – weitere werden unterdrückt.",
  "A client": "Ein Client",
  "Electricity price now: {p} {cur}/kWh": "Strompreis gerade: {p} {cur}/kWh",
  "Power cycle": "Strom-Zyklus",
  "by {user}": "von {user}",
  "Switch changed": "Schalter geändert",
  "Settings changed": "Einstellungen geändert",
  "History deleted": "Verlauf gelöscht",
  "Sleep method tested": "Schlafmethode getestet",
  "Cost (dynamic price)": "Kosten (dynamischer Preis)",
  "Boot time trend (monthly average)": "Bootzeit-Trend (Monatsmittel)",
  "Rising boot times can mean a failing disk, updates or a slow BIOS.": "Steigende Bootzeiten können auf eine sterbende Platte, Updates oder ein langsames BIOS hindeuten.",
  "Month": "Monat",
  "timeouts": "Timeouts",
  "Wake – timeout": "Wecken – Timeout",
  "Wake": "Wecken",
  "Checking…": "Prüfe…",
  "Everything looks fine.": "Alles sieht gut aus.",
  "Works, with warnings.": "Funktioniert, mit Warnungen.",
  "Something needs fixing.": "Etwas muss behoben werden.",
  "ok": "ok",
  "warn": "Warnung",
  "error": "Fehler",
  "Version": "Version",
  "Config file": "Config-Datei",
  "Time zone": "Zeitzone",
  "ssh client": "SSH-Client",
  "Magic packet": "Magic Packet",
  "SSH key": "SSH-Schlüssel",
  "Connection": "Verbindung",
  "Broker": "Broker",
  "Day timeline": "Tages-Zeitleiste",
  "Previous day": "Vorheriger Tag",
  "Next day": "Nächster Tag",
  "Bars: when each server was awake. Circles: wakes (red = timeout), squares: sleeps, triangles: warnings. Hover for who woke it.": "Balken: wann der Server wach war. Kreise: Weckvorgänge (rot = Timeout), Quadrate: Schlafen, Dreiecke: Warnungen. Mit der Maus sieht man, wer geweckt hat.",
  "Audit log": "Audit-Log",
  "Audit log (who did what)": "Audit-Log (wer hat was gemacht)",
  "Self-check": "Selbsttest",
  "Check again": "Erneut prüfen",
  "Checks the setup without changing anything: files, time zone, network path for the magic packet, SSH keys, Home Assistant entities, MQTT and the services.": "Prüft das Setup, ohne etwas zu ändern: Dateien, Zeitzone, Netzwerkweg für das Magic Packet, SSH-Schlüssel, Home-Assistant-Entitäten, MQTT und die Dienste.",
  "Max. wakes per client and day": "Max. Weckvorgänge pro Client und Tag",
  "0 = no limit": "0 = kein Limit",
  "A client is an IP address plus User-Agent. When one wakes the servers more often than this in 24 hours, further wakes from it are suppressed and the overview suggests an ignore rule.": "Ein Client ist IP-Adresse plus User-Agent. Weckt einer die Server in 24 Stunden öfter, werden weitere Weckvorgänge von ihm unterdrückt und die Übersicht schlägt eine Ignorier-Regel vor.",
  "Price sensor (dynamic tariff)": "Preis-Sensor (dynamischer Tarif)",
  "Price sensor: a Home Assistant sensor with the current price per kWh (Tibber, aWATTar, Octopus …). Costs are then counted with the price at that moment; the fixed price is only the fallback. Prices in ct/kWh are converted.": "Preis-Sensor: ein Home-Assistant-Sensor mit dem aktuellen Preis pro kWh (Tibber, aWATTar, Octopus …). Die Kosten werden dann mit dem Preis des jeweiligen Moments gerechnet; der feste Preis ist nur der Ersatz. Preise in ct/kWh werden umgerechnet.",
  "UPS protection": "USV-Schutz",
  "Optional, via Home Assistant (NUT, APC …). While the UPS runs on battery, no server is woken; after the delay the servers are put to sleep.": "Optional, über Home Assistant (NUT, APC …). Solange die USV auf Akku läuft, wird kein Server geweckt; nach der Wartezeit werden die Server schlafen gelegt.",
  "UPS entity": "USV-Entität",
  "State that means \"on battery\"": "Zustand für \"auf Akku\"",
  "Sleep after (min)": "Schlafen nach (min)",
  "Servers (keys, empty = all)": "Server (Keys, leer = alle)",
  "For a NUT status sensor use the state": "Für einen NUT-Status-Sensor den Zustand",
  "(also matches \"OB DISCHRG\").": "verwenden (passt auch auf \"OB DISCHRG\").",
  "Test sleep method": "Schlafmethode testen",
  "Checks login / reachability without putting the server to sleep": "Prüft Login bzw. Erreichbarkeit, ohne den Server schlafen zu legen",
  "Emergency power cycle": "Notfall-Strom-Zyklus",
  "Smart plug (Home Assistant)": "Steckdose (Home Assistant)",
  "Off for (s)": "Aus für (s)",
  "At most per day": "Höchstens pro Tag",
  "Last resort when a wake times out: switch the plug off and on again, then send the magic packet once more. Needs \"Restore on AC power loss\" or \"Wake on power\" in the BIOS. Never while the UPS is on battery.": "Letzter Ausweg, wenn ein Wecken im Timeout endet: Steckdose aus- und wieder einschalten, dann noch einmal das Magic Packet senden. Braucht \"Restore on AC power loss\" bzw. \"Wake on power\" im BIOS. Nie, solange die USV auf Akku läuft.",
  // 1.5
  "Sign in with a passkey": "Mit Passkey anmelden",
  "Passkey sign-in was cancelled.": "Passkey-Anmeldung abgebrochen.",
  "Passkeys need HTTPS (or localhost).": "Passkeys brauchen HTTPS (oder localhost).",
  "Own title": "Eigener Titel",
  "Own text": "Eigener Text",
  "Logo URL": "Logo-URL",
  "{service} is starting": "{service} startet",
  "Big is starting, the film begins in a moment.": "Big startet, gleich geht der Film los.",
  "Optional. {service} and {server} are replaced. Without a text the page shows the usual one. The progress bar and \"about … s left\" use the median boot time of the last wakes.": "Optional. {service} und {server} werden ersetzt. Ohne Text zeigt die Seite den üblichen. Fortschrittsbalken und \"noch etwa … s\" nutzen den Median der letzten Bootzeiten.",
  "Two instances": "Zwei Instanzen",
  "For a second wake-on-demand, e.g. next to the Zoraxy in the DMZ. Enter the leading instance here: this one then asks it to wake, so there is one cooldown, one history and no double wakes. It keeps its own rules (ignore rules, quiet hours). Sleeping, schedules, calendar, backups, presence, UPS and reports only run on the leading instance. If it can't be reached, this one wakes on its own.": "Für ein zweites wake-on-demand, z. B. neben dem Zoraxy in der DMZ. Hier die führende Instanz eintragen: Diese hier bittet sie dann ums Wecken – ein Cooldown, ein Verlauf, keine doppelten Wakes. Eigene Regeln (Ignorier-Regeln, Ruhezeiten) gelten weiter. Schlafen, Zeitpläne, Kalender, Backups, Anwesenheit, USV und Berichte laufen nur auf der führenden Instanz. Ist sie nicht erreichbar, weckt diese hier selbst.",
  "Leading instance (API port)": "Führende Instanz (API-Port)",
  "Token there (permission \"peer\")": "Token dort (Recht \"peer\")",
  "Name of this instance": "Name dieser Instanz",
  "On the leading instance: Settings → API tokens → new token with the permission \"peer\". Leave empty if this is the only or the leading instance.": "Auf der führenden Instanz: Einstellungen → API-Tokens → neues Token mit dem Recht \"peer\". Leer lassen, wenn dies die einzige oder die führende Instanz ist.",
  "Permissions per server": "Rechte pro Server",
  "With SSO roles (DASHBOARD_ADMIN_GROUPS): which servers a group may see and wake. One per line:": "Mit SSO-Rollen (DASHBOARD_ADMIN_GROUPS): welche Server eine Gruppe sehen und wecken darf. Eine Zeile pro Gruppe:",
  "Groups that are not listed see all servers; admins always see everything.": "Nicht aufgeführte Gruppen sehen alle Server; Admins sehen immer alles.",
  "Updates": "Updates",
  "Check for new versions on GitHub (twice a day)": "Auf GitHub nach neuen Versionen suchen (zweimal am Tag)",
  "Only shows a hint with a link to the release notes on the overview. Nothing is downloaded or installed.": "Zeigt nur einen Hinweis mit Link zu den Release-Notes in der Übersicht. Es wird nichts heruntergeladen oder installiert.",
  "API tokens": "API-Tokens",
  "Own tokens for scripts, Prometheus, the Home Assistant integration, Sonarr/Radarr or a second instance – each with only the permissions it needs, and revocable one by one. The token is shown once, right after you create it.": "Eigene Tokens für Skripte, Prometheus, die Home-Assistant-Integration, Sonarr/Radarr oder eine zweite Instanz – jedes nur mit den nötigen Rechten und einzeln widerrufbar. Das Token wird nur einmal angezeigt, direkt nach dem Anlegen.",
  "Create token": "Token anlegen",
  "Revoke": "Widerrufen",
  "Revoke the token {name}? Scripts using it stop working.": "Token {name} widerrufen? Skripte, die es nutzen, funktionieren dann nicht mehr.",
  "No tokens yet.": "Noch keine Tokens.",
  "Permissions": "Rechte",
  "Last used": "Zuletzt benutzt",
  "Copy it now – it is not shown again:": "Jetzt kopieren – es wird nicht noch einmal angezeigt:",
  "The old api_token (WAKE_API_TOKEN) is set as well and may do everything.": "Das alte api_token (WAKE_API_TOKEN) ist zusätzlich gesetzt und darf alles.",
  "read status": "Status lesen", "wake via /check": "wecken über /check", "Prometheus": "Prometheus",
  "wake, sleep, switches (HA integration)": "wecken, schlafen, Schalter (HA-Integration)", "webhook (Sonarr, Radarr)": "Webhook (Sonarr, Radarr)",
  "wake relay": "Weck-Relay", "second instance": "zweite Instanz",
  "Passkeys": "Passkeys",
  "Sign in with Face ID, Touch ID, Windows Hello or a security key instead of typing the password. Needs HTTPS. The password keeps working.": "Anmelden mit Face ID, Touch ID, Windows Hello oder einem Sicherheitsschlüssel statt Passwort. Braucht HTTPS. Das Passwort funktioniert weiter.",
  "Add passkey for this device": "Passkey für dieses Gerät hinzufügen",
  "iPhone Mike": "iPhone Mike",
  "No passkeys yet.": "Noch keine Passkeys.",
  "Passkey added": "Passkey hinzugefügt",
  "Delete passkey {name}?": "Passkey {name} löschen?",
  "Passkeys are only available with the password login (DASHBOARD_PASSWORD).": "Passkeys gibt es nur mit dem Passwort-Login (DASHBOARD_PASSWORD).",
  "Created": "Angelegt",
  "Backup": "Sicherung",
  "Config and the whole history (statistics, notes, passkeys) in one file – e.g. before moving the container. Restoring replaces both; the current config stays available under YAML → Earlier versions.": "Config und der ganze Verlauf (Statistik, Notizen, Passkeys) in einer Datei – z. B. vor einem Umzug des Containers. Beim Einspielen wird beides ersetzt; die aktuelle Config bleibt unter YAML → Frühere Versionen erhalten.",
  "Download backup": "Sicherung herunterladen",
  "Restore everything": "Alles einspielen",
  "Only the config": "Nur die Config",
  "Only the history": "Nur den Verlauf",
  "Restore…": "Einspielen…",
  "Restore this backup? The current {what} is replaced.": "Diese Sicherung einspielen? {what} wird ersetzt.",
  "config and history": "Config und Verlauf",
  "Restored: {what}": "Eingespielt: {what}",
  "Note for this day, e.g. BIOS update": "Notiz für diesen Tag, z. B. BIOS-Update",
  "Add note": "Notiz hinzufügen",
  "All servers": "Alle Server",
  "Notes": "Notizen",
  "Delete this note?": "Diese Notiz löschen?",
  "Version {v} is available (installed: {c}).": "Version {v} ist verfügbar (installiert: {c}).",
  "Release notes": "Release-Notes",
  "This instance follows {url}: wakes, sleeping and statistics happen there.": "Diese Instanz folgt {url}: Wecken, Schlafen und Statistik laufen dort.",
  "The leading instance is not reachable ({err}) – this one wakes on its own.": "Die führende Instanz ist nicht erreichbar ({err}) – diese hier weckt selbst.",
  "Suggested wakes for {name}": "Vorschlag: {name} früher wecken",
  "from the wakes of the last 4 weeks": "aus den Wakes der letzten 4 Wochen",
  "{days}: usually needed around {usual} (in {n} of 4 weeks)": "{days}: meist gegen {usual} gebraucht (in {n} von 4 Wochen)",
  "Wake at {time}": "Um {time} wecken",
  "daily": "täglich",
  "No thanks": "Nein danke",
  "Scheduled wake added": "Geplantes Wecken hinzugefügt",
  "Sonarr (queue)": "Sonarr (Warteschlange)",
  "Radarr (queue)": "Radarr (Warteschlange)",
  "Instances": "Instanzen",
  "Primary": "Führende Instanz",
  "Token added": "Token angelegt", "Token revoked": "Token widerrufen", "Backup downloaded": "Sicherung heruntergeladen",
  "Backup restored": "Sicherung eingespielt", "Note": "Notiz", "Note deleted": "Notiz gelöscht", "Passkey deleted": "Passkey gelöscht",
  "api": "API", "hook": "Webhook", "peer": "Zweite Instanz",
  "{n} false wakes in 30 days: {what}": "{n} Fehlwecker in 30 Tagen: {what}",
  "{f} of {n} wakes nobody used": "{f} von {n} Weckvorgängen ungenutzt",
  "Requests to this path wake the server, but nothing follows.": "Anfragen auf diesen Pfad wecken den Server, danach passiert nichts.",
  "This app wakes the server, but nothing follows.": "Diese App weckt den Server, danach passiert nichts.",
  "Keep waking": "Weiter wecken",
  "Jobs": "Jobs",
  "running": "läuft",
  "done": "fertig",
  "cancelled": "abgebrochen",
  "never run": "noch nie gelaufen",
  "Step {i} of {n}: {what}": "Schritt {i} von {n}: {what}",
  "last run {ago}": "zuletzt {ago}",
  "next {t}": "nächster Lauf {t}",
  "Cancel": "Abbrechen",
  "Run now": "Jetzt starten",
  "{n} steps": "{n} Schritte",
  "Run {name} now?": "{name} jetzt starten?",
  "Job started": "Job gestartet",
  "Job is being cancelled": "Job wird abgebrochen",
  "Job cancelled": "Job abgebrochen",
  "Job finished": "Job fertig",
  "Job failed": "Job fehlgeschlagen",
  "Week": "Woche",
  "False wakes": "Fehlwecker",
  "Energy": "Strom",
  "per wake": "pro Wecken",
  "No wakes yet.": "Noch keine Weckvorgänge.",
  "awake {m} min": "{m} Min. wach",
  "{n} requests after": "{n} Anfragen danach",
  "false wake": "Fehlwecker",
  "used": "genutzt",
  "job": "Job",
  "job done": "Job fertig",
  "job failed": "Job fehlgeschlagen",
  "job cancelled": "Job abgebrochen",
  "Wake ledger": "Weck-Buch",
  "Every wake with what it cost until the server slept again, and whether anybody used it. A false wake: woken by a request, but afterwards at most a few real requests (or only the same path again) – usually an app checking in the background.": "Jeder Weckvorgang mit seinen Kosten bis zum nächsten Schlafen und ob jemand den Server genutzt hat. Ein Fehlwecker: durch eine Anfrage geweckt, danach aber höchstens ein paar echte Anfragen (oder nur derselbe Pfad) – meist eine App, die im Hintergrund nachfragt.",
  "Last wakes": "Letzte Weckvorgänge",
  "False wake: at most … requests after the wake": "Fehlwecker: höchstens … Anfragen danach",
  "3, 0 = off": "3, 0 = aus",
  "SABnzbd (downloads, post-processing)": "SABnzbd (Downloads, Nachbearbeitung)",
  "Count downloads waiting for post-processing": "Downloads zählen, die auf die Nachbearbeitung warten",
  "A fixed list of steps for one server, e.g. the night import: wake, check the mount, let SABnzbd post-process, wait until SABnzbd, Sonarr and Radarr are idle, sleep. Run from the overview, Home Assistant, the API or on a schedule. While a job runs, auto-sleep leaves the server alone.": "Eine feste Folge von Schritten für einen Server, z. B. der Nacht-Import: wecken, Mount prüfen, SABnzbd nachbearbeiten lassen, warten bis SABnzbd, Sonarr und Radarr fertig sind, schlafen legen. Start über die Übersicht, Home Assistant, die API oder nach Zeitplan. Solange ein Job läuft, legt Auto-Schlaf den Server nicht schlafen.",
  "Steps: wake, sleep, command (SSH, exit 0 = ok), http, sabnzbd (resume_pp, pause_pp, resume, pause), homeassistant, wait, wait_idle. A step with optional: true may fail without stopping the job.": "Schritte: wake, sleep, command (SSH, Exit 0 = ok), http, sabnzbd (resume_pp, pause_pp, resume, pause), homeassistant, wait, wait_idle. Ein Schritt mit optional: true darf fehlschlagen, ohne den Job zu stoppen.",
  "YAML, as under jobs: in config.yaml. Keys shown as ******** stay as they are.": "YAML wie unter jobs: in der config.yaml. Als ******** angezeigte Schlüssel bleiben erhalten.",
  "Quarantine after … false wakes": "Quarantäne nach … Fehlweckern",
  "within (days)": "innerhalb von (Tagen)",
  "blocked for (hours)": "gesperrt für (Stunden)",
  "0 = off, e.g. 3": "0 = aus, z. B. 3",
  "Quarantine: a client that keeps waking the server for nothing may not wake it for a while. It just gets the sleeping server, nothing breaks. The overview lists blocked clients with a button to release them.": "Quarantäne: Ein Client, der den Server immer wieder umsonst weckt, darf ihn eine Weile nicht mehr wecken. Er sieht einfach den schlafenden Server, kaputt geht nichts. Die Übersicht zeigt gesperrte Clients mit einem Knopf zum Freigeben.",
  "Client names": "Gerätenamen",
  "Names for the devices that wake the servers, used in the cost per device and the quarantine. One per line: IP = Name": "Namen für die Geräte, die die Server wecken – für die Kosten pro Gerät und die Quarantäne. Eins pro Zeile: IP = Name",
  "Client quarantined": "Client in Quarantäne",
  "Disk problem": "Problem mit einer Platte",
  "Buttons in ntfy notifications": "Knöpfe in ntfy-Benachrichtigungen",
  "Address of wake-on-demand for your phone": "Adresse von wake-on-demand fürs Handy",
  "API token (permission \"control\")": "API-Token (Berechtigung „control“)",
  "Optional. ntfy messages then get buttons: keep awake for 2 hours and sleep now (wake, up, not sleeping), cancel (job started) and run again (job failed). The phone calls the API port directly, so it must reach it (VPN, or the forward-auth port behind your proxy). The token is sent to your ntfy server with each message: use a private topic and a token that may only do this.": "Optional. ntfy-Nachrichten bekommen dann Knöpfe: 2 Stunden wach halten und jetzt schlafen (Wecken, wach, schläft nicht), abbrechen (Job gestartet) und nochmal starten (Job fehlgeschlagen). Das Handy ruft den API-Port direkt auf und muss ihn also erreichen (VPN oder der Forward-Auth-Port hinter deinem Proxy). Der Token geht mit jeder Nachricht an deinen ntfy-Server: Nimm ein privates Topic und einen Token, der nur das darf.",
  "Cheapest hour: with cheapest, a job runs in the cheapest stretch of a time window, e.g. cheapest: {window: \"00:00-06:00\", hours: 2}. The prices come from the price sensor (Settings → Energy) – Nord Pool, EPEX Spot, Tibber or Energi Data Service publish the prices of today and tomorrow there. Without prices the job starts when the window begins.": "Günstigste Stunde: Mit cheapest läuft ein Job in der günstigsten Zeit eines Fensters, z. B. cheapest: {window: \"00:00-06:00\", hours: 2}. Die Preise kommen vom Preis-Sensor (Einstellungen → Energie) – Nord Pool, EPEX Spot, Tibber oder Energi Data Service liefern dort die Preise von heute und morgen. Ohne Preise startet der Job zu Beginn des Fensters.",
  "Family page": "Familienseite",
  "Show a simple status page at /family": "Einfache Statusseite unter /family anzeigen",
  "For everyone at home: awake, starting or asleep, and a button to wake. No login, no history, no settings – it only opens from your own networks.": "Für alle zu Hause: wach, startet oder schläft, und ein Knopf zum Wecken. Kein Login, kein Verlauf, keine Einstellungen – sie öffnet sich nur aus deinen eigenen Netzen.",
  "Title": "Titel",
  "Media server": "Medienserver",
  "Servers (empty = all)": "Server (leer = alle)",
  "Networks (empty = private ones)": "Netze (leer = private)",
  "Proxy in front of it": "Proxy davor",
  "Show the \"Wake\" button": "Knopf „Wecken“ anzeigen",
  "Open it at": "Aufrufen unter",
  "Config backup to Git": "Config-Backup nach Git",
  "Every saved change becomes a commit in a repository of yours (GitHub, Gitea or Forgejo), so you can see who changed what and go back. Tokens and passwords are committed as ******** unless you allow it.": "Jede gespeicherte Änderung wird ein Commit in einem Repository von dir (GitHub, Gitea oder Forgejo). So siehst du, wer was geändert hat, und kannst zurück. Tokens und Passwörter landen als ********, außer du erlaubst es.",
  "Repository": "Repository",
  "Token (may write to it)": "Token (darf hineinschreiben)",
  "Branch": "Branch",
  "File": "Datei",
  "Commit tokens and passwords too (only for a private repository)": "Tokens und Passwörter mit committen (nur bei einem privaten Repository)",
  "Back up now": "Jetzt sichern",
  "Disk check (SMART)": "Plattencheck (SMART)",
  "Check the disks after a wake": "Platten nach dem Wecken prüfen",
  "Disks (empty = all)": "Platten (leer = alle)",
  "At most every (hours)": "Höchstens alle (Stunden)",
  "with sudo": "mit sudo",
  "Reads the SMART data over the SSH login of the sleep settings (needs smartmontools on the server) and warns when a disk fails its self-assessment, gets new bad sectors, is worn out or too hot.": "Liest die SMART-Daten über den SSH-Login der Schlaf-Einstellungen (braucht smartmontools auf dem Server) und warnt, wenn eine Platte ihren Selbsttest nicht besteht, neue defekte Sektoren bekommt, verschlissen oder zu heiß ist.",
  "Check disks now": "Platten jetzt prüfen",
  "Cost per device": "Kosten pro Gerät",
  "{who} may not wake {server} until {t}": "{who} darf {server} bis {t} nicht wecken",
  "{n} false wakes – quarantine": "{n} Fehlwecker – Quarantäne",
  "Release": "Freigeben",
  "Quarantine released": "Quarantäne aufgehoben",
  "Disks checked": "Platten geprüft",
  "Config backed up": "Config gesichert",
  "Released": "Freigegeben",
  "Disks": "Platten",
  "not checked yet": "noch nicht geprüft",
  "checked {ago}": "geprüft {ago}",
  "Problem": "Problem",
  "check failed": "Prüfung fehlgeschlagen",
  "max. {c} °C": "max. {c} °C",
  "OK": "OK",
  "{n} disks": "{n} Platten",
  "{n} disks OK": "{n} Platten OK",
  "next {t} – cheapest time ({p} {cur}/kWh)": "nächster Lauf {t} – günstigste Zeit ({p} {cur}/kWh)",
  "next {t} – window start, no prices yet": "nächster Lauf {t} – Fensterbeginn, noch keine Preise",
  "Device": "Gerät",
  "quarantined": "in Quarantäne",
  "No wakes by requests yet.": "Noch keine Weckvorgänge durch Anfragen.",
  "Last backup {ago}: {r}": "Letztes Backup {ago}: {r}",
  "unchanged": "unverändert",
  "Last backup {ago} failed: {e}": "Letztes Backup {ago} fehlgeschlagen: {e}",
  "Saving…": "Speichere…",
  "Checking…": "Prüfe…",
  "family": "Familienseite",
  "Set up the config backup first (repository and token)": "Richte zuerst das Config-Backup ein (Repository und Token)",
  "No disk check configured for this server (smart)": "Für diesen Server ist kein Plattencheck eingerichtet (smart)",
  "Add from template": "Aus Vorlage hinzufügen",
  "for server": "für Server",
  "Add": "Hinzufügen",
  "Chains: with then, a job starts other jobs after a run without errors, e.g. then: [offsite_backup] after the night import.": "Ketten: Mit then startet ein Job nach einem fehlerfreien Lauf weitere Jobs, z. B. then: [offsite_backup] nach dem Nacht-Import.",
  "Template added – fill in the placeholders (KEY, URLs) and save": "Vorlage eingefügt – Platzhalter (KEY, URLs) ausfüllen und speichern",
  "Night import": "Nacht-Import",
  "Offsite backup": "Offsite-Backup",
  "Update window": "Update-Fenster",
  "ZFS scrub in the cheapest hours": "ZFS-Scrub in den günstigsten Stunden",
  "Scan the Jellyfin library": "Jellyfin-Bibliothek scannen",
  "Let Jellyfin scan its library, give it time, then sleep. Chain it after the night import: remove sleep there and add then: [jellyfin_scan].":
    "Jellyfin die Bibliothek scannen lassen, Zeit geben, dann schlafen legen. Als Kette nach dem Nacht-Import: dort sleep entfernen und then: [jellyfin_scan] ergänzen.",
  "Wake at night, let SABnzbd post-process, wait until SABnzbd, Sonarr and Radarr are idle, sleep.": "Nachts wecken, SABnzbd nachbearbeiten lassen, warten bis SABnzbd, Sonarr und Radarr fertig sind, schlafen legen.",
  "Wake once a week, run restic (or rsync) to the offsite target, check it, sleep.": "Einmal pro Woche wecken, restic (oder rsync) zum Offsite-Ziel laufen lassen, prüfen, schlafen legen.",
  "Wake on Saturday morning, install updates, pull new containers, check the service, sleep.": "Samstagmorgen wecken, Updates installieren, neue Container ziehen, Dienst prüfen, schlafen legen.",
  "Scrub the pool once a night in the cheapest 3 hours between midnight and 7, then sleep.": "Den Pool nachts in den günstigsten 3 Stunden zwischen 0 und 7 Uhr scrubben, dann schlafen legen.",
  "Wake on DNS lookup": "Wecken per DNS-Abfrage",
  "Reads the query log of AdGuard Home or Pi-hole 6. When a device resolves the hostname of a service, the server starts waking a few seconds before the first request arrives. Quiet hours, UPS, wake limit and quarantine apply as for requests.": "Liest das Abfrageprotokoll von AdGuard Home oder Pi-hole 6. Sobald ein Gerät den Hostnamen eines Dienstes auflöst, startet der Server ein paar Sekunden bevor die erste Anfrage kommt. Ruhezeiten, USV, Weck-Limit und Quarantäne gelten wie bei Anfragen.",
  "AdGuard Home": "AdGuard Home",
  "DNS server": "DNS-Server",
  "Connected instances and plugins": "Verbundene Instanzen und Plugins",
  "Type": "Typ",
  "Last contact": "Letzter Kontakt",
  "Last wake request": "Letzte Weck-Anfrage",
  "Zoraxy plugin": "Zoraxy-Plugin",
  "second instance": "zweite Instanz",
  "{n} in total": "{n} insgesamt",
  "They ask this instance before waking, so quiet hours, quarantine and the history apply to them too.": "Sie fragen diese Instanz vor dem Wecken, deshalb gelten Ruhezeiten, Quarantäne und Verlauf auch für sie.",
  "Address": "Adresse",
  "User (AdGuard only)": "Benutzer (nur AdGuard)",
  "Pi-hole 6": "Pi-hole 6",
  "Only these devices (empty = all)": "Nur diese Geräte (leer = alle)",
  "Ignore": "Ignorieren",
  "Check every (s)": "Prüfen alle (s)",
  "Connected: {n} lookups in the log, {m} for your services": "Verbunden: {n} Abfragen im Protokoll, {m} für deine Dienste",
  "last wake from {host} ({client}) {ago}": "zuletzt geweckt durch {host} ({client}) {ago}",
  "no wake from a lookup yet": "noch kein Wecken durch eine Abfrage",
  "Prediction": "Vorhersage",
  "Learn when the server is needed": "Lernen, wann der Server gebraucht wird",
  "Wake shortly before": "Kurz vorher wecken",
  "Minutes before": "Minuten vorher",
  "Sleep sooner when not needed (min)": "Früher schlafen, wenn nicht gebraucht (Min.)",
  "Counts as usual from (% of weeks)": "Gilt als üblich ab (% der Wochen)",
  "Look back (weeks)": "Zurückschauen (Wochen)",
  "Uses the wake history: per weekday and hour, in how many of the last weeks a request really used the server (false wakes don't count). It needs at least two weeks of history.": "Nutzt den Weck-Verlauf: pro Wochentag und Stunde, in wie vielen der letzten Wochen eine Anfrage den Server wirklich genutzt hat (Fehlwecker zählen nicht). Braucht mindestens zwei Wochen Verlauf.",
  "Usually needed": "Meist gebraucht",
  "still learning (needs 2 weeks of history)": "lernt noch (braucht 2 Wochen Verlauf)",
  "no regular times yet": "noch keine festen Zeiten",
  "next {t} ({p} % of the weeks)": "nächste {t} ({p} % der Wochen)",
  "wakes beforehand": "weckt vorher",
  "usually not needed now – sleeps after {n} min idle": "gerade meist nicht gebraucht – schläft nach {n} Min. Leerlauf",
  "Usage pattern": "Nutzungsmuster",
  "In how many of the last weeks a request really used the server, per weekday and hour. The prediction wakes the server shortly before the usual times and lets it sleep sooner outside them.": "In wie vielen der letzten Wochen eine Anfrage den Server wirklich genutzt hat, pro Wochentag und Stunde. Die Vorhersage weckt kurz vor den üblichen Zeiten und lässt ihn außerhalb früher schlafen.",
  "{n} weeks": "{n} Wochen",
  "A disk check is already running": "Ein Plattencheck läuft schon",
};

let lang = localStorage.getItem("wod-lang") || ((navigator.language || "en").toLowerCase().startsWith("de") ? "de" : "en");
let theme = localStorage.getItem("wod-theme") || "dark";

function t(key, params = {}) {
  let s = (lang === "de" && DE[key]) || key;
  for (const [k, v] of Object.entries(params)) s = s.replaceAll("{" + k + "}", v);
  return s;
}

// Translates static text, placeholders and titles; [data-dyn] parts are rendered by JS.
const origText = new WeakMap();
const ATTRS = ["placeholder", "title", "aria-label"];
function translateTree(root) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const el = n.parentElement;
    if (!el || el.closest("script, style, [data-dyn]")) continue;
    if (!origText.has(n)) origText.set(n, n.nodeValue);
    const o = origText.get(n), k = o.trim();
    if (k) n.nodeValue = o.replace(k, t(k));
  }
  const els = root.querySelectorAll ? [root, ...root.querySelectorAll("*")] : [];
  els.forEach((el) => {
    if (!el.getAttribute || el.closest("[data-dyn]")) return;
    ATTRS.forEach((a) => {
      if (!el.hasAttribute(a)) return;
      const key = "i18n" + a.replace(/-./g, (m) => m[1].toUpperCase());
      if (!(key in el.dataset)) el.dataset[key] = el.getAttribute(a);
      el.setAttribute(a, t(el.dataset[key]));
    });
  });
}

function applyTheme() {
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
  else delete document.documentElement.dataset.theme;
}

function applyPrefs() {
  document.documentElement.lang = lang;
  $$("[data-lang]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.lang === lang)));
  $$(".theme-select").forEach((s) => { s.value = theme; });
  translateTree(document.body);
}

$$("[data-lang]").forEach((b) => b.addEventListener("click", () => {
  if (b.dataset.lang === lang) return;
  lang = b.dataset.lang;
  localStorage.setItem("wod-lang", lang);
  applyPrefs();
  servicesForFilter = [];
  $("#histService").innerHTML = `<option value="">${esc(t("All services"))}</option>`;
  // Unsaved settings stay in the form, only its labels change.
  if (!$("#main").classList.contains("hidden")) { if (unsaved()) { renderEyebrows(); markChanges(); } else switchTab(currentTab); }
  else if (!$("#loginHint").dataset.custom) $("#loginHint").textContent = t("Sign in to the dashboard.");
}));
$$(".theme-select").forEach((s) => s.addEventListener("change", () => {
  theme = s.value;
  localStorage.setItem("wod-theme", theme);
  applyTheme();
  $$(".theme-select").forEach((o) => { o.value = theme; });
}));

// ---------------------------------------------------------------- state ----
let currentTab = "overview";
let overviewTimer = null;
let logTimer = null;
let logSeq = 0;
let logLines = [];
let histOldest = null;
let defaults = {};
let servicesForFilter = [];

async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: { "X-Requested-With": "wake-dashboard" }, credentials: "same-origin" };
  if (opts.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.body);
  }
  const res = await fetch("api/" + path, init);
  let data = {};
  try { data = await res.json(); } catch (_) { /* empty */ }
  if (res.status === 401 && path !== "login") { showLogin(); throw new Error(t("Login required")); }
  if (!res.ok || data.ok === false) throw new Error(t(data.error || res.statusText));
  return data;
}

function toast(msg) {
  const el = document.createElement("div");
  el.className = "toast"; el.textContent = msg;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 3000);
}

function ago(ts) {
  if (!ts) return "–";
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return t("{n}s ago", { n: Math.round(s) });
  if (s < 3600) return t("{n} min ago", { n: Math.round(s / 60) });
  if (s < 86400) return t("{n} h ago", { n: Math.round(s / 3600) });
  return t("{n} d ago", { n: Math.round(s / 86400) });
}
const locale = () => (lang === "de" ? "de-DE" : undefined);
const fmtTime = (ts) => new Date(ts * 1000).toLocaleString(locale());
const fmtClock = (ts) => new Date(ts * 1000).toLocaleTimeString(locale());

// ---------------------------------------------------------------- auth ----
function showLogin(hint) {
  stopTimers();
  stopLive();
  $("#main").classList.add("hidden");
  $("#menu").open = false;
  formBase = yamlBase = null;
  $("#login").classList.remove("hidden");
  $("#loginHint").textContent = hint || t("Sign in to the dashboard.");
  if (hint) $("#loginHint").dataset.custom = "1"; else delete $("#loginHint").dataset.custom;
  $("#password").focus();
}

function showMain() {
  $("#login").classList.add("hidden");
  $("#main").classList.remove("hidden");
  switchTab(location.hash.slice(1) || "overview");
  startLive();
}

// ---------------------------------------------------------- live updates ----
// Server-Sent Events: the server pushes wakes, sleeps and power changes; the overview
// then reloads at once. Without them (old proxy, too many tabs) it polls every 5 s.
let live = null, liveOn = false, liveDebounce = null, liveRetry = null;
function setLive(on) {
  if (on === liveOn) return;
  liveOn = on;
  $("#liveDot").classList.toggle("offline", !on);
  $("#liveDot").title = t(on ? "Live updates on" : "Live updates off – refreshing every 5 s");
  if (currentTab === "overview" && overviewTimer) { clearInterval(overviewTimer); overviewTimer = setInterval(loadOverview, on ? 30000 : 5000); }
}
function startLive() {
  if (!window.EventSource || live) return;
  clearTimeout(liveRetry);
  live = new EventSource("api/stream");
  live.addEventListener("hello", () => setLive(true));
  live.addEventListener("change", (e) => {
    let ev = {};
    try { ev = JSON.parse(e.data); } catch (_) { /* ignore */ }
    clearTimeout(liveDebounce);
    liveDebounce = setTimeout(() => {
      if (currentTab === "overview") loadOverview();
      if (currentTab === "history" && $$("#history tbody tr").length <= 100) loadHistory(true);
      if (ev.event === "power_cycle" || (ev.event === "ups" && ev.on_battery)) toast(t(ev.event === "ups" ? "UPS on battery" : "Power cycled via smart plug"));
    }, 300);
  });
  live.onerror = () => {
    setLive(false);
    if (live && live.readyState === EventSource.CLOSED) {   // refused (e.g. 503): try again later
      live = null;
      liveRetry = setTimeout(startLive, 60000);
    }
  };
}
function stopLive() {
  if (live) live.close();
  live = null;
  clearTimeout(liveRetry);
  setLive(false);
}

$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#loginError").textContent = "";
  try {
    await api("login", { method: "POST", body: { password: $("#password").value } });
    $("#password").value = "";
    sessionInfo.role = "admin";
    document.body.classList.remove("role-user");
    showMain();
  } catch (err) { $("#loginError").textContent = err.message; }
});

// WebAuthn options come as JSON with base64url strings; the browser wants ArrayBuffers.
const b64u = {
  dec: (v) => Uint8Array.from(atob(v.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((v.length + 3) % 4)), (c) => c.charCodeAt(0)).buffer,
  enc: (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""),
};
function credentialJSON(c) {
  const r = c.response, out = { id: c.id, rawId: b64u.enc(c.rawId), type: c.type, clientExtensionResults: c.getClientExtensionResults ? c.getClientExtensionResults() : {},
    authenticatorAttachment: c.authenticatorAttachment || undefined, response: { clientDataJSON: b64u.enc(r.clientDataJSON) } };
  if (r.attestationObject) { out.response.attestationObject = b64u.enc(r.attestationObject); if (r.getTransports) out.response.transports = r.getTransports(); }
  if (r.authenticatorData) {
    out.response.authenticatorData = b64u.enc(r.authenticatorData);
    out.response.signature = b64u.enc(r.signature);
    if (r.userHandle) out.response.userHandle = b64u.enc(r.userHandle);
  }
  return out;
}
async function rawApi(path) {   // options endpoints answer with the WebAuthn JSON directly
  const res = await fetch("api/" + path, { method: "POST", headers: { "X-Requested-With": "wake-dashboard" }, credentials: "same-origin" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(t(data.error || res.statusText));
  return data;
}
$("#passkeyLogin").addEventListener("click", async () => {
  $("#loginError").textContent = "";
  if (!window.isSecureContext || !navigator.credentials) { $("#loginError").textContent = t("Passkeys need HTTPS (or localhost)."); return; }
  try {
    const o = await rawApi("passkey/options");
    const cred = await navigator.credentials.get({ publicKey: { ...o, challenge: b64u.dec(o.challenge),
      allowCredentials: (o.allowCredentials || []).map((c) => ({ ...c, id: b64u.dec(c.id) })) } });
    await api("passkey/login", { method: "POST", body: { credential: credentialJSON(cred) } });
    sessionInfo.role = "admin";
    document.body.classList.remove("role-user");
    showMain();
  } catch (err) {
    $("#loginError").textContent = err && err.name === "NotAllowedError" ? t("Passkey sign-in was cancelled.") : err.message;
  }
});

let sessionInfo = {};
$("#logout").addEventListener("click", async () => {
  if (sessionInfo.sso && sessionInfo.logout_url) { location.href = sessionInfo.logout_url; return; }
  await api("logout", { method: "POST" }).catch(() => {});
  showLogin(t("Signed out."));
});

// ---------------------------------------------------------------- tabs ----
function stopTimers() {
  clearInterval(overviewTimer); clearInterval(logTimer);
  overviewTimer = logTimer = null;
}

const isAdmin = () => sessionInfo.role !== "user";
function switchTab(tab) {
  if (!["overview", "stats", "history", "logs", "settings"].includes(tab)) tab = "overview";
  if (!isAdmin() && ["history", "logs", "settings"].includes(tab)) tab = "overview";
  currentTab = tab;
  history.replaceState(null, "", "#" + tab);
  $$("nav button").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tab);
    if (b.dataset.tab === tab) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  });
  renderEyebrows();
  $$("main > section").forEach((s) => s.classList.toggle("hidden", s.id !== "tab-" + tab));
  stopTimers();
  if (tab === "overview") { loadOverview(); overviewTimer = setInterval(loadOverview, liveOn ? 30000 : 5000); }
  if (tab === "history") loadHistory(true);
  if (tab === "stats") loadStats();
  if (tab === "logs") { renderLogs(); pollLogs(); logTimer = setInterval(pollLogs, 2000); }
  if (tab === "settings") setSettingsMode(settingsMode);
}
function openTab(tab) {
  if (tab === currentTab && unsaved()) return;
  if (!mayLeave()) return;
  switchTab(tab);
  window.scrollTo(0, 0);
}
$$("nav button").forEach((b) => b.addEventListener("click", () => openTab(b.dataset.tab)));
$("header .brand").addEventListener("click", (e) => { e.preventDefault(); openTab("overview"); });
document.addEventListener("click", (e) => { if (!$("#menu").contains(e.target)) $("#menu").open = false; });

// "Saturday, December 26 · wake-on-demand" above every page title.
function renderEyebrows() {
  const day = new Date().toLocaleDateString(lang === "de" ? "de-DE" : "en-US", { weekday: "long", day: "numeric", month: "long" });
  $$(".eyebrow").forEach((el) => { el.textContent = `${day} · wake-on-demand`; });
}

// One line under the title: what every server is doing right now.
function renderSituation(servers) {
  const state = (s) => (s.waiting > 0 ? ["warn", t("is waking up")] : s.sleeping && s.awake ? ["warn", t("is going to sleep")]
    : s.awake ? ["on", t("is awake")] : ["off", t("is asleep")]);
  $("#situation").innerHTML = servers.map((s) => {
    const [cls, txt] = state(s);
    return `<div><i class="dot ${cls}"></i><b>${esc(s.name)}</b> <span>${esc(txt)}</span></div>`;
  }).join("");
}

const icon = (d) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`;
const ICONS = {
  power: "M16.56,5.44L15.11,6.89C16.84,7.94 18,9.83 18,12A6,6 0 0,1 12,18A6,6 0 0,1 6,12C6,9.83 7.16,7.94 8.88,6.88L7.44,5.44C5.36,6.88 4,9.28 4,12A8,8 0 0,0 12,20A8,8 0 0,0 20,12C20,9.28 18.64,6.88 16.56,5.44M13,3H11V13H13",
  calendar: "M5 3H6V1H8V3H16V1H18V3H19C20.11 3 21 3.89 21 5V19C21 20.1 20.11 21 19 21H5C3.9 21 3 20.11 3 19V5C3 3.89 3.9 3 5 3M5 19H19V9H5V19M5 7H19V5H5V7M17 11V13H7V11H17",
  timer: "M12,20A7,7 0 0,1 5,13A7,7 0 0,1 12,6A7,7 0 0,1 19,13A7,7 0 0,1 12,20M19.03,7.39L20.45,5.97C20,5.46 19.55,5 19.04,4.56L17.62,6C16.07,4.74 14.12,4 12,4A9,9 0 0,0 3,13A9,9 0 0,0 12,22C17,22 21,17.97 21,13C21,10.88 20.26,8.93 19.03,7.39M11,14H13V8H11M15,1H9V3H15V1Z",
  alert: "M11,15H13V17H11V15M11,7H13V13H11V7M12,2C6.47,2 2,6.5 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2M12,20A8,8 0 0,1 4,12A8,8 0 0,1 12,4A8,8 0 0,1 20,12A8,8 0 0,1 12,20Z",
  mute: "M22.11,21.46L2.39,1.73L1.11,3L5.83,7.72C5.29,8.73 5,9.86 5,11V17L3,19V20H18.11L20.84,22.73L22.11,21.46M7,18V11C7,10.39 7.11,9.79 7.34,9.23L16.11,18H7M10,21H14A2,2 0 0,1 12,23A2,2 0 0,1 10,21M8.29,5.09C8.82,4.75 9.4,4.5 10,4.29C10,4.19 10,4.1 10,4A2,2 0 0,1 12,2A2,2 0 0,1 14,4C14,4.1 14,4.19 14,4.29C16.97,5.17 19,7.9 19,11V15.8L17,13.8V11A5,5 0 0,0 12,6C11.22,6 10.45,6.2 9.76,6.56L8.29,5.09Z",
  unknown: "M15,20A1,1 0 0,0 14,19H13V17H17A2,2 0 0,0 19,15V5A2,2 0 0,0 17,3H7A2,2 0 0,0 5,5V15A2,2 0 0,0 7,17H11V19H10A1,1 0 0,0 9,20H2V22H9A1,1 0 0,0 10,23H14A1,1 0 0,0 15,22H22V20H15M7,15V5H17V15H7M11.95,6C11.17,6 10.55,6.18 10.07,6.5C9.61,6.89 9.38,7.4 9.39,8.1L9.4,8.13H11.11C11.12,7.86 11.2,7.65 11.36,7.5C11.5,7.38 11.72,7.31 11.95,7.31C12.22,7.31 12.45,7.4 12.61,7.56C12.77,7.73 12.85,7.96 12.85,8.22C12.85,8.5 12.78,8.75 12.64,8.95C12.5,9.16 12.33,9.33 12.1,9.5C11.65,9.78 11.34,10.05 11.17,10.29C11,10.5 10.89,10.89 10.89,11.33H12.67C12.67,11.06 12.7,10.84 12.78,10.68C12.86,10.5 13,10.36 13.24,10.21C13.64,10 13.97,9.74 14.22,9.39C14.5,9.03 14.62,8.67 14.62,8.22C14.62,7.55 14.38,7 13.9,6.61C13.42,6.2 12.77,6 11.95,6M10.89,12.22V14H12.67V12.22H10.89Z",
};

// ------------------------------------------------------------ overview ----
async function loadOverview() {
  let d;
  try { d = await api("overview"); } catch (_) { return; }
  const notices = [];
  if (!d.history_persistent) notices.push(t("Wake history is kept in memory only (data folder not writable) and is lost on restart. Mount the config folder writable – see README."));
  if (!d.config_writable) notices.push(t("The config file is read-only, so settings can't be saved from here. Mount it without <code>:ro</code>."));
  if (d.mqtt && d.mqtt.enabled && !d.mqtt.connected) notices.push(t("MQTT not connected"));
  if (d.ups && d.ups.on_battery) notices.push(`<b>${t("UPS on battery")}</b> ${d.ups.since ? `(${t("since {t}", { t: fmtClockShort(d.ups.since) })})` : ""} – ${t("no wakes, servers go to sleep after the delay.")}`);
  const wl = d.wake_limit || {};
  (wl.clients || []).forEach((c) => notices.push(`${esc(t("{app} reached the wake limit: {n} wakes in 24 h – further wakes are suppressed.", {
    app: (c.app || t("A client")) + (c.client ? ` (${c.client})` : ""), n: c.count }))}
    ${isAdmin() && c.user_agent ? ignoreButtons("", c.user_agent) : ""}`));
  const price = d.energy && d.energy.price_now != null
    ? `<div class="notice">${esc(t("Electricity price now: {p} {cur}/kWh", { p: Number(d.energy.price_now).toLocaleString(locale(), { minimumFractionDigits: 3, maximumFractionDigits: 3 }), cur: d.energy.currency || "" }))}</div>` : "";
  if (d.primary) {
    notices.push(d.primary.error ? esc(t("The leading instance is not reachable ({err}) – this one wakes on its own.", { err: d.primary.error })) : null);
  }
  const info = [];
  if (d.primary && !d.primary.error) info.push(esc(t("This instance follows {url}: wakes, sleeping and statistics happen there.", { url: d.primary.url })));
  if (d.update && d.update.available) info.push(`${esc(t("Version {v} is available (installed: {c}).", { v: d.update.latest, c: d.update.current }))} <a href="${esc(d.update.url)}" target="_blank" rel="noopener">${t("Release notes")}</a>`);
  const bySrv = {};
  (d.suggestions || []).forEach((x) => (bySrv[x.name] = bySrv[x.name] || []).push(x));
  const sugg = Object.entries(bySrv).map(([name, list]) => `<div class="notice suggest"><div>${esc(t("Suggested wakes for {name}", { name }))}
    <span class="muted small">${esc(t("from the wakes of the last 4 weeks"))}</span>
    ${list.map((x) => `<div class="sugg-row"><span>${esc(t("{days}: usually needed around {usual} (in {n} of 4 weeks)", { days: fmtDays(x.point), usual: x.usual, n: x.weeks }))}</span>
      <span class="row-wrap inline-actions"><button class="small" data-sugg-apply='${esc(JSON.stringify(x))}'>${esc(t("Wake at {time}", { time: x.point.split(" ").pop() }))}</button>
      <button class="small ghost" data-sugg-dismiss='${esc(JSON.stringify(x))}'>${t("No thanks")}</button></span></div>`).join("")}</div></div>`).join("");
  const fw = (d.false_wakes || []).map((x) => `<div class="notice suggest"><div>${esc(t("{n} false wakes in 30 days: {what}", {
      n: x.false, what: x.type === "path" ? x.value : `User-Agent „${x.value}“` }))}
    <span class="muted small">${esc([x.app, x.servers.join(", "), x.kwh != null ? `${fmtNum(x.kwh, 2)} kWh` : "",
      x.cost != null ? `${fmtNum(x.cost, 2)} ${(d.energy && d.energy.currency) || ""}` : "",
      t("{f} of {n} wakes nobody used", { f: x.false, n: x.total })].filter(Boolean).join(" · "))}</span>
    <div class="sugg-row"><span>${esc(t(x.type === "path" ? "Requests to this path wake the server, but nothing follows." : "This app wakes the server, but nothing follows."))}</span>
      <span class="row-wrap inline-actions"><button class="small" data-fw-ignore='${esc(JSON.stringify(x))}'>${t(x.type === "path" ? "Ignore path" : "Ignore UA")}</button>
      <button class="small ghost" data-fw-dismiss='${esc(JSON.stringify(x))}'>${t("Keep waking")}</button></span></div></div></div>`).join("");
  const names = d.client_names || {};
  const quar = (d.quarantine || []).map((x) => `<div class="notice suggest"><div>${esc(t("{who} may not wake {server} until {t}", {
      who: [names[x.client] || x.client, x.app].filter(Boolean).join(" · "), server: serverName(x.server), t: fmtTime(x.until) }))}
    <div class="sugg-row"><span class="muted small">${esc(t("{n} false wakes – quarantine", { n: x.count }))}</span>
      <span class="row-wrap inline-actions"><button class="small ghost" data-q-release='${esc(JSON.stringify({ client: x.client, user_agent: x.user_agent }))}'>${t("Release")}</button></span></div></div></div>`).join("");
  $("#notices").innerHTML = notices.filter(Boolean).map((n) => `<div class="notice warn">${n}</div>`).join("") +
    info.map((n) => `<div class="notice">${n}</div>`).join("") + sugg + fw + quar +
    (d.presence && d.presence.home != null ? `<div class="notice ${d.presence.home ? "ok" : ""}">${d.presence.home
      ? `${t("Someone home")}: ${esc(d.presence.who.join(", "))}` : t("Nobody home")}</div>` : "") + price;
  bindIgnoreButtons($("#notices"));
  $$("[data-sugg-apply]", $("#notices")).forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    try { await api("suggestions/apply", { method: "POST", body: JSON.parse(b.dataset.suggApply) }); toast(t("Scheduled wake added")); }
    catch (err) { toast(err.message); }
    loadOverview();
  }));
  $$("[data-sugg-dismiss]", $("#notices")).forEach((b) => b.addEventListener("click", async () => {
    await api("suggestions/dismiss", { method: "POST", body: JSON.parse(b.dataset.suggDismiss) }).catch(() => {});
    loadOverview();
  }));
  $$("[data-fw-ignore]", $("#notices")).forEach((b) => b.addEventListener("click", async () => {
    const x = JSON.parse(b.dataset.fwIgnore);
    b.disabled = true;
    try { await api("ignore", { method: "POST", body: { type: x.type, value: x.value } }); toast(t("Ignore rule added and applied")); }
    catch (err) { toast(err.message); }
    loadOverview();
  }));
  $$("[data-q-release]", $("#notices")).forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    try { await api("quarantine/release", { method: "POST", body: JSON.parse(b.dataset.qRelease) }); toast(t("Released")); }
    catch (err) { toast(err.message); }
    loadOverview();
  }));
  $$("[data-fw-dismiss]", $("#notices")).forEach((b) => b.addEventListener("click", async () => {
    await api("false-wakes/dismiss", { method: "POST", body: JSON.parse(b.dataset.fwDismiss) }).catch(() => {});
    loadOverview();
  }));
  (d.servers || []).forEach((s) => { serverNames[s.key] = s.name; });
  renderJobs(d.jobs || []);
  renderPeers(d.peers || []);
  overviewMeta = d;

  const st = d.stats;
  let wakes24 = 0, wakes7 = 0, timeouts = 0;
  const boots = [];
  Object.values(st.servers).forEach((s) => {
    wakes24 += s.wakes_24h || 0; wakes7 += s.wakes_7d || 0; timeouts += s.timeouts_7d || 0;
    if (s.avg_boot_7d) boots.push(s.avg_boot_7d);
  });
  const avgBoot = boots.length ? fmtNum(boots.reduce((a, b) => a + b, 0) / boots.length, 1) : "–";
  $("#stats").innerHTML = [
    ["power", wakes24, "", "Wakes", "last 24 h"], ["calendar", wakes7, "", "Wakes", "last 7 days"],
    ["timer", avgBoot, boots.length ? "s" : "", "Boot time", "average, 7 days"],
    ["alert", timeouts, "", "Timeouts", "last 7 days", timeouts ? "warn" : "ok"],
    ["mute", st.suppressed_24h, "", "Suppressed", "requests, 24 h"], ["unknown", st.rejected_24h, "", "Unknown hosts", "last 24 h"],
  ].map(([ic, v, unit, name, info, rating]) => `<div class="tile ${rating === "warn" ? "t-warn" : ""}">
    <div class="top">${icon(ICONS[ic])}${rating ? `<b class="c-${rating}">${t(rating === "ok" ? "Good" : "Check")}</b>` : ""}</div>
    <div class="v">${esc(v)}${unit ? `<small>${unit}</small>` : ""}</div><div class="name">${esc(t(name))}</div><div class="l">${esc(t(info))}</div></div>`).join("");
  renderSituation(d.servers || []);

  const focused = document.activeElement;
  if (!(focused && focused.tagName === "SELECT" && $("#servers").contains(focused)))
    $("#servers").innerHTML = d.servers.map(serverCard).join("");
  $$("#servers [data-wake]").forEach((b) => b.addEventListener("click", () => wakeService(b.dataset.wake, b)));
  bindServerActions($("#servers"));

  const tr = st.top_triggers_7d;
  $("#triggers").innerHTML = tr.length
    ? `<thead><tr><th>${t("Wakes")}</th><th>${t("Service")}</th><th>${t("Path")}</th><th>${t("User-Agent")}</th><th></th></tr></thead><tbody>` +
      tr.map((x) => `<tr><td>${x.count}</td><td>${esc(x.service)}</td><td class="mono">${esc(x.path || "–")}</td>
        <td class="mono">${esc(x.user_agent || "–")}</td><td>${ignoreButtons(x.path, x.user_agent)}</td></tr>`).join("") + "</tbody>"
    : `<tbody><tr><td class="muted">${t("No wakes recorded yet.")}</td></tr></tbody>`;
  bindIgnoreButtons($("#triggers"));
}

let overviewMeta = {};
function serverCard(s) {
  let badge;
  if (s.waiting > 0) badge = `<span class="badge waking">${t("Waking…")}</span>`;
  else if (s.sleeping && s.awake) badge = `<span class="badge waking">${t("Going to sleep…")}</span>`;
  else if (!s.awake && s.in_quiet_hours) badge = `<span class="badge quiet">${t("Quiet hours active")}</span>`;
  else if (s.awake && s.awake_too_long) badge = `<span class="badge bad">${t("Not sleeping for {n} h", { n: hoursSince(s.awake_since) })}</span>`;
  else if (s.awake) badge = `<span class="badge up">${t("Awake")}</span>`;
  else badge = `<span class="badge down">${t("Asleep")}</span>`;
  const lw = s.last_wake;
  let last = t("never");
  if (lw) {
    const res = lw.status === "ok" ? t("up after {n}s", { n: lw.wait_seconds })
      : lw.status === "timeout" ? `<span class="error">${t("timeout")}</span>` : t("in progress");
    const by = lw.source === "request" ? `${esc(lw.host)}${esc(lw.path || "")}` : esc(t(lw.source));
    last = `${ago(lw.ts)} · ${res}<br><span class="muted mono">${by}</span>`;
  }
  const rows = s.services.map((v) => `<tr>
      <td><b>${esc(v.name)}</b><div class="muted small">${esc(v.hosts.join(", ") || t("no hostname"))}${v.health_path ? ` · <span class="mono">${esc(v.health_path)}</span>` : ""}</div></td>
      <td class="mono">${v.port}</td>
      <td>${v.reachable ? `<span class="badge up">${t("up")}</span>` : `<span class="badge down">${t("down")}</span>`}</td>
      <td><button class="small" data-wake="${esc(v.key)}" ${v.reachable ? "disabled" : ""}>${t("Wake now")}</button></td>
    </tr>`).join("");
  const meta = [[t("Last wake"), last]];
  if (s.awake && s.awake_since) meta.push([t("Awake since"), `${fmtClockShort(s.awake_since)} (${ago(s.awake_since)})`]);
  if (s.auto_sleep_minutes) {
    let txt = !s.switches.auto_sleep ? t("off")
      : s.awake && s.sleep_in != null && !s.keep_awake_until && !(s.holds || []).length
        ? t("in {n} min (idle {i} min)", { n: Math.ceil(s.sleep_in / 60), i: Math.floor(s.idle_seconds / 60) })
        : t("after {n} min idle", { n: s.auto_sleep_minutes });
    meta.push([t("Auto-sleep"), txt]);
  }
  if (s.keep_awake_until) {
    const forever = s.keep_awake_until - Date.now() / 1000 > 86400 * 365;
    meta.push([t("Keep awake"), forever ? t("Until switched off") : t("Kept awake until {t}", { t: fmtClockShort(s.keep_awake_until) })]);
  }
  if (s.wake_schedule.length) meta.push([t("Scheduled wake"), `${esc(s.wake_schedule.join(", "))}${s.switches.wake_schedule ? (s.next_wake ? ` · <span class="muted">${t("Next scheduled wake")}: ${fmtTime(s.next_wake)}</span>` : "") : ` · ${t("off")}`}`]);
  if (s.quiet_hours) meta.push([t("Quiet hours"), `${esc(s.quiet_hours)}${s.switches.quiet_hours ? "" : ` · ${t("off")}`}`
    + ((s.quiet_hours_except || []).length ? `<br><span class="muted">${esc(t("except {list}", { list: s.quiet_hours_except.join(", ") }))}</span>` : "")]);
  if (s.watts != null || s.energy_today_kwh != null) {
    const cur = overviewMeta.energy || {};
    meta.push([t("Power"), esc(t("{w} W · today {kwh} kWh", { w: s.watts != null ? Math.round(s.watts) : "–", kwh: (s.energy_today_kwh || 0).toFixed(2) }))
      + (s.cost_today != null ? ` · ${esc(s.cost_today.toFixed(2))} ${esc(cur.currency || "")}` : "")]);
  }
  if (s.holds && s.holds.length) meta.push([t("Kept awake by"), s.holds.map((h) =>
    `${esc(h.type === "backup" ? t("backup window") : h.reason)}${h.until ? ` <span class="muted">(${t("until {t}", { t: fmtClockShort(h.until) })})</span>` : ""}`).join("<br>")]);
  if (s.busy_reason) meta.push([t("Busy"), esc(s.busy_reason)]);
  if (s.depends_on.length) meta.push([t("Depends on"), esc(s.depends_on.join(", "))]);
  if (s.power_cycle) meta.push([t("Power cycle"), `<span class="mono">${esc(s.power_cycle)}</span>`]);
  if (s.disks) meta.push([t("Disks"), diskText(s.disks)]);
  if (s.prediction) meta.push([t("Usually needed"), predictionText(s.prediction)]);
  if (s.needed_by.length) meta.push([t("Needed by"), esc(s.needed_by.join(", "))]);
  if (s.cooldown_left > 0) meta.push([t("Cooldown"), t("{n}s left (no new packets)", { n: s.cooldown_left })]);
  if (s.waiting > 0) meta.push([t("Waiting"), t("{n} request(s) held", { n: s.waiting })]);

  const switches = [];
  if (!isAdmin()) { /* switches are settings */ } else if (s.auto_sleep_minutes) switches.push(["auto_sleep", t("Auto-sleep")]);
  if (s.wake_schedule.length) switches.push(["wake_schedule", t("Scheduled wake")]);
  if (s.quiet_hours) switches.push(["quiet_hours", t("Quiet hours")]);
  const switchHtml = switches.map(([f, label]) =>
    `<label class="toggle"><input type="checkbox" data-switch="${f}" data-server="${esc(s.key)}" ${s.switches[f] ? "checked" : ""}><span></span>${esc(label)}</label>`).join("");
  const keep = s.keep_awake_until
    ? `<button class="small ghost" data-keep="0" data-server="${esc(s.key)}">${t("Stop keeping awake")}</button>`
    : `<select class="small-select" data-keep-select="${esc(s.key)}"><option value="">${t("Keep awake")}…</option>
        <option value="1">${t("1 hour")}</option><option value="3">${t("3 hours")}</option><option value="8">${t("8 hours")}</option>
        <option value="-1">${t("Until switched off")}</option></select>`;
  const actions = `<div class="row-wrap actions">${keep}${s.can_sleep ? `<button class="small ghost" data-sleep="${esc(s.key)}" data-name="${esc(s.name)}" ${s.awake ? "" : "disabled"}>${t("Sleep now")}</button>` : ""}${switchHtml}</div>`;
  return `<div class="card server-card">
    <div class="head"><div><div class="name">${esc(s.name)}</div><div class="muted mono">${esc(s.ip)} · ${esc(s.mac)}</div></div>${badge}</div>
    <dl class="meta">${meta.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>
    ${actions}
    <table class="table"><tbody>${rows}</tbody></table></div>`;
}

const DAY_SHORT = { en: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], de: ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"] };
function dayShort(i) { return (DAY_SHORT[lang] || DAY_SHORT.en)[i]; }

// "Mon–Fri 20–21, Sat 11–12" from the 7×24 grid of shares (same hours on neighbouring days merged).
function usualFromGrid(grid, min) {
  const spans = {};
  (grid || []).forEach((hours, d) => {
    let start = null;
    for (let h = 0; h <= 24; h++) {
      const on = h < 24 && hours[h] >= min;
      if (on && start === null) start = h;
      if (!on && start !== null) { const k = `${String(start).padStart(2, "0")}–${String(h).padStart(2, "0")}`; (spans[k] = spans[k] || []).push(d); start = null; }
    }
  });
  return Object.entries(spans).map(([span, days]) => {
    const groups = [];
    days.forEach((d) => { const g = groups[groups.length - 1]; if (g && d === g[g.length - 1] + 1) g.push(d); else groups.push([d]); });
    return [days[0], `${groups.map((g) => g.length === 1 ? dayShort(g[0]) : `${dayShort(g[0])}–${dayShort(g[g.length - 1])}`).join(", ")} ${span}`];
  }).sort((a, b) => a[0] - b[0] || a[1].localeCompare(b[1])).map((x) => x[1]);
}

function predictionText(p) {
  if (!p.weeks || p.weeks < 2) return `<span class="muted">${esc(t("still learning (needs 2 weeks of history)"))}</span>`;
  const usual = usualFromGrid(p.grid, p.min_share);
  const parts = [usual.length ? esc(usual.slice(0, 5).join(", ")) : `<span class="muted">${esc(t("no regular times yet"))}</span>`];
  if (p.next_use) parts.push(`<span class="muted">${esc(t("next {t} ({p} % of the weeks)", { t: fmtTime(p.next_use), p: Math.round(100 * (p.next_share || 0)) }))}${p.prewake ? ` · ${esc(t("wakes beforehand"))}` : ""}</span>`);
  if (p.quiet_ahead && p.early_sleep_minutes) parts.push(`<span class="muted">${esc(t("usually not needed now – sleeps after {n} min idle", { n: p.early_sleep_minutes }))}</span>`);
  return parts.join("<br>");
}

function renderUsage(servers) {
  const card = $("#usageCard");
  const list = (servers || []).filter((s) => s.prediction && s.prediction.grid);
  card.hidden = !list.length;
  if (!list.length) return;
  $("#usageGrid").innerHTML = list.map((s) => {
    const g = s.prediction.grid;
    const head = `<tr><th></th>${Array.from({ length: 24 }, (_, h) => `<th>${h % 3 === 0 ? h : ""}</th>`).join("")}</tr>`;
    const rows = g.map((hours, d) => `<tr><th>${esc(dayShort(d))}</th>${hours.map((v, h) =>
      `<td title="${esc(`${dayShort(d)} ${h}:00 – ${Math.round(v * 100)} %`)}" style="--v:${v}"></td>`).join("")}</tr>`).join("");
    return `<div class="usage"><b>${esc(s.name)}</b> <span class="muted small">${esc(t("{n} weeks", { n: s.prediction.weeks }))}</span>
      <table class="heat">${head}${rows}</table></div>`;
  }).join("");
}

function diskText(dk) {
  if (!dk.checked) return `<span class="muted">${t("not checked yet")}</span>`;
  const when = `<span class="muted">${esc(t("checked {ago}", { ago: ago(dk.checked) }))}</span>`;
  if ((dk.warnings || []).length) return `<span class="badge bad">${t("Problem")}</span> ${esc(dk.warnings.join("; "))}<br>${when}`;
  if (dk.error && !dk.disks) return `<span class="badge bad">${t("check failed")}</span> ${esc(dk.error)}<br>${when}`;
  const temp = dk.max_temperature != null ? ` · ${t("max. {c} °C", { c: dk.max_temperature })}` : "";
  return `<span class="badge up">${t("OK")}</span> ${esc(t("{n} disks", { n: dk.disks }))}${esc(temp)} · ${when}`;
}

// "mon-fri 18:55" -> "Mo–Fr" in German, "Mon–Fri" in English (display only; the config keeps the English form).
function fmtDays(point) {
  const parts = point.split(" ");
  if (parts.length < 2) return t("daily");
  const de = { mon: "Mo", tue: "Di", wed: "Mi", thu: "Do", fri: "Fr", sat: "Sa", sun: "So", weekdays: "Mo–Fr", weekend: "Sa, So", daily: "täglich" };
  const en = { mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun", weekdays: "Mon–Fri", weekend: "Sat, Sun", daily: "daily" };
  const map = lang === "de" ? de : en;
  return parts.slice(0, -1).join(" ").split(",").map((g) => g.split("-").map((x) => map[x] || x).join("–")).join(", ");
}
function hoursSince(ts) { return ts ? Math.floor((Date.now() / 1000 - ts) / 3600) : 0; }
const fmtClockShort = (ts) => new Date(ts * 1000).toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" });

function bindServerActions(root) {
  $$("[data-sleep]", root).forEach((b) => b.addEventListener("click", async () => {
    if (!confirm(t("Put {name} to sleep now?", { name: b.dataset.name }))) return;
    b.disabled = true;
    try { await api(`server/${encodeURIComponent(b.dataset.sleep)}/sleep`, { method: "POST" }); toast(t("Sleep command sent")); }
    catch (err) { toast(err.message); }
    setTimeout(loadOverview, 800);
  }));
  $$("[data-keep-select]", root).forEach((sel) => sel.addEventListener("change", () => {
    if (sel.value) keepAwake(sel.dataset.keepSelect, Number(sel.value));
  }));
  $$("[data-keep]", root).forEach((b) => b.addEventListener("click", () => keepAwake(b.dataset.server, 0)));
  $$("[data-switch]", root).forEach((c) => c.addEventListener("change", async () => {
    try { await api(`server/${encodeURIComponent(c.dataset.server)}/switch`, { method: "POST", body: { flag: c.dataset.switch, enabled: c.checked } }); toast(t("Saved")); }
    catch (err) { toast(err.message); c.checked = !c.checked; }
    loadOverview();
  }));
}

async function keepAwake(key, hours) {
  try { await api(`server/${encodeURIComponent(key)}/keep-awake`, { method: "POST", body: { hours } }); toast(t("Saved")); }
  catch (err) { toast(err.message); }
  loadOverview();
}

async function wakeService(key, btn) {
  btn.disabled = true; btn.textContent = t("Waking…");
  try { await api("wake/" + encodeURIComponent(key), { method: "POST" }); toast(t("Wake started")); }
  catch (err) { toast(err.message); }
  setTimeout(loadOverview, 800);
}

function ignoreButtons(path, ua) {
  const p = (path || "").split("?")[0];
  let out = "";
  if (p && p !== "/") out += `<button class="small ghost" data-ignore-path="${esc(p)}" title="${esc(t("Add path prefix to ignore rules"))}">${t("Ignore path")}</button> `;
  if (ua) out += `<button class="small ghost" data-ignore-ua="${esc(ua)}" title="${esc(t("Add User-Agent to ignore rules"))}">${t("Ignore UA")}</button>`;
  return out;
}

function bindIgnoreButtons(root) {
  $$("[data-ignore-path]", root).forEach((b) => b.addEventListener("click", () => addIgnore("path", b.dataset.ignorePath)));
  $$("[data-ignore-ua]", root).forEach((b) => b.addEventListener("click", () => addIgnore("user_agent", b.dataset.ignoreUa)));
}

async function addIgnore(type, value) {
  value = prompt(t(type === "path" ? "Ignore requests whose path starts with:" : "Ignore requests whose User-Agent contains:"), value);
  if (!value) return;
  try { await api("ignore", { method: "POST", body: { type, value } }); toast(t("Ignore rule added and applied")); }
  catch (err) { toast(err.message); }
}

// ---------------------------------------------------------------- jobs ----
const fmtNum = (v, digits) => Number(v).toLocaleString(locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits });
const JOB_BADGE = { running: "waking", ok: "up", error: "bad", cancelled: "down" };
const JOB_STATUS = { running: "running", ok: "done", error: "failed", cancelled: "cancelled" };
function renderPeers(peers) {
  const el = $("#peers");
  if (!peers.length) { el.innerHTML = ""; return; }
  const now = Date.now() / 1000;
  el.innerHTML = `<h2>${t("Connected instances and plugins")}</h2><div class="table-wrap"><table class="table small"><thead><tr><th>${t("Name")}</th><th>${t("Type")}</th>
    <th>${t("Last contact")}</th><th>${t("Last wake request")}</th></tr></thead><tbody>${peers.map((p) => {
      const stale = now - (p.last || 0) > 86400;
      const kind = p.kind === "zoraxy" ? `${t("Zoraxy plugin")}${p.version ? ` ${p.version}` : ""}` : t("second instance");
      return `<tr><td><b>${esc(p.name)}</b> <span class="muted mono">${esc(p.ip)}</span></td><td>${esc(kind)}</td>
        <td>${p.last ? `<span class="${stale ? "error" : ""}">${esc(ago(p.last))}</span>` : "–"}</td>
        <td>${p.last_ask ? esc(ago(p.last_ask)) + ` <span class="muted">(${esc(t("{n} in total", { n: p.asks }))})</span>` : "–"}</td></tr>`;
    }).join("")}</tbody></table></div>
    <p class="hint">${esc(t("They ask this instance before waking, so quiet hours, quarantine and the history apply to them too."))}</p>`;
}

function renderJobs(jobs) {
  const el = $("#jobs");
  if (!jobs.length) { el.innerHTML = ""; return; }
  el.innerHTML = `<h2>${t("Jobs")}</h2><div class="jobs">${jobs.map((j) => {
    const last = j.last || {};
    const st = j.running ? "running" : last.status;
    const badge = st ? `<span class="badge ${JOB_BADGE[st] || ""}">${esc(t(JOB_STATUS[st] || st))}</span>` : `<span class="badge down">${t("never run")}</span>`;
    const pct = Math.round(100 * Math.max(0, (last.step || 1) - 1) / Math.max(1, last.steps || 1));
    const progress = j.running ? `<div class="small">${esc(t("Step {i} of {n}: {what}", { i: last.step, n: last.steps, what: last.current || "" }))}</div>
      <div class="job-bar"><span style="width:${pct}%"></span></div>` : "";
    const ch = j.cheapest;
    const cur = (overviewMeta.energy || {}).currency || "";
    const next = ch && j.next_run === ch.start
      ? (ch.forecast ? t("next {t} – cheapest time ({p} {cur}/kWh)", { t: fmtTime(ch.start), p: ch.price != null ? fmtNum(ch.price, 3) : "–", cur })
        : t("next {t} – window start, no prices yet", { t: fmtTime(ch.start) }))
      : (j.next_run ? t("next {t}", { t: fmtClockShort(j.next_run) }) : "");
    const when = [last.started ? t("last run {ago}", { ago: ago(last.started) }) : "", last.message && !j.running ? last.message : "",
      next].filter(Boolean).map(esc).join(" · ");
    const log = (last.log || []).map((l) => `<div class="${l.ok ? "" : "bad-text"}">${fmtClockShort(l.ts)} ${esc(l.text)}</div>`).join("");
    const button = j.running ? `<button class="small ghost danger" data-job-cancel="${esc(j.key)}">${t("Cancel")}</button>`
      : `<button class="small" data-job-run="${esc(j.key)}" data-name="${esc(j.name)}">${t("Run now")}</button>`;
    return `<div class="card job"><div class="row-between"><div><b>${esc(j.name)}</b> <span class="muted small">${esc(serverName(j.server))}</span> ${badge}</div>
      <div class="row-wrap">${button}</div></div>
      ${progress}<div class="muted small">${when}</div>
      <details><summary class="small">${esc(t("{n} steps", { n: j.steps.length }))}</summary><ol class="small">${j.steps.map((x) => `<li>${esc(x)}</li>`).join("")}</ol>
      ${log ? `<div class="small mono job-log">${log}</div>` : ""}</details></div>`;
  }).join("")}</div>`;
  $$("[data-job-run]", el).forEach((b) => b.addEventListener("click", async () => {
    if (!window.confirm(t("Run {name} now?", { name: b.dataset.name }))) return;
    b.disabled = true;
    try { await api(`jobs/${b.dataset.jobRun}/run`, { method: "POST" }); toast(t("Job started")); } catch (err) { toast(err.message); }
    loadOverview();
  }));
  $$("[data-job-cancel]", el).forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    try { await api(`jobs/${b.dataset.jobCancel}/cancel`, { method: "POST" }); toast(t("Job is being cancelled")); } catch (err) { toast(err.message); }
    loadOverview();
  }));
}

async function loadLedger() {
  if (!isAdmin()) return;
  let d;
  try { d = await api(`ledger?days=${Math.max(statsDays, 28)}`); } catch (_) { return; }
  const cur = d.currency || "";
  const rows = d.weeks.slice(0, 16);
  $("#ledgerWeeks").innerHTML = rows.length ? `<div class="table-wrap"><table class="table small"><thead><tr><th>${t("Week")}</th><th>${t("Server")}</th><th>${t("Wakes")}</th>
    <th>${t("False wakes")}</th><th>${t("Awake")}</th><th>${t("Energy")}</th><th>${t("Cost")}</th><th>${t("per wake")}</th></tr></thead><tbody>${rows.map((w) => `<tr>
    <td>${esc(w.week)}</td><td>${esc(w.name)}</td><td>${w.wakes}</td>
    <td>${w.false ? `<span class="badge bad">${w.false}</span>${w.false_wh ? ` <span class="muted">${fmtNum(w.false_wh / 1000, 2)} kWh</span>` : ""}` : "0"}</td>
    <td>${fmtNum(w.awake_h, 1)} h</td><td>${w.measured ? fmtNum(w.wh / 1000, 2) + " kWh" : "–"}</td>
    <td>${w.measured && w.cost ? fmtNum(w.cost, 2) + " " + esc(cur) : "–"}</td><td>${w.wh_per_wake != null ? w.wh_per_wake + " Wh" : "–"}</td></tr>`).join("")}</tbody></table></div>`
    : `<p class="muted small">${t("No wakes yet.")}</p>`;
  const names = d.client_names || {};
  const qset = new Set((d.quarantine || []).map((x) => x.client + "|" + x.user_agent));
  const cl = d.clients || [];
  $("#ledgerClients").innerHTML = cl.length ? `<div class="table-wrap"><table class="table small"><thead><tr><th>${t("Device")}</th><th>${t("App")}</th><th>${t("Wakes")}</th>
    <th>${t("False wakes")}</th><th>${t("Awake")}</th><th>${t("Energy")}</th><th>${t("Cost")}</th></tr></thead><tbody>${cl.map((c) => `<tr>
    <td>${esc(names[c.client] || c.client || "–")}${names[c.client] ? ` <span class="muted mono">${esc(c.client)}</span>` : ""}${qset.has(c.client + "|" + c.user_agent) ? ` <span class="badge bad">${t("quarantined")}</span>` : ""}</td>
    <td>${esc(c.app || "–")}</td><td>${c.wakes}</td><td>${c.false ? `<span class="badge bad">${c.false}</span>` : "0"}</td>
    <td>${fmtNum(c.awake_h, 1)} h</td><td>${c.measured ? fmtNum(c.wh / 1000, 2) + " kWh" : "–"}</td>
    <td>${c.measured && c.cost ? fmtNum(c.cost, 2) + " " + esc(cur) : "–"}</td></tr>`).join("")}</tbody></table></div>`
    : `<p class="muted small">${t("No wakes by requests yet.")}</p>`;
  $("#ledgerWakes").innerHTML = `<div class="table-wrap"><table class="table small"><tbody>${d.wakes.slice(0, 30).map((w) => `<tr>
    <td>${fmtTime(w.ts)}</td><td>${esc(serverName(w.server))}</td><td>${esc(w.source === "request" ? (w.app || w.client || "") + " " + (w.path || "") : t(w.source))}</td>
    <td>${ledgerBits(w, cur)}</td></tr>`).join("")}</tbody></table></div>`;
}
function ledgerBits(e, cur) {
  const bits = [];
  cur = cur || (overviewMeta && overviewMeta.energy ? overviewMeta.energy.currency : "") || "";
  if (e.awake_s) bits.push(esc(t("awake {m} min", { m: Math.round(e.awake_s / 60) })));
  if (e.wh != null) bits.push(`${fmtNum(e.wh, 0)} Wh`);
  if (e.cost) bits.push(`${fmtNum(e.cost, 2)} ${esc(cur)}`);
  if (e.requests != null && e.source === "request") bits.push(esc(t("{n} requests after", { n: e.requests })));
  if (e.verdict === "false") bits.push(`<span class="badge bad">${t("false wake")}</span>`);
  else if (e.verdict === "used") bits.push(`<span class="badge up">${t("used")}</span>`);
  return bits.join(" · ");
}

// ------------------------------------------------------------- history ----
async function loadHistory(reset) {
  if (reset) { histOldest = null; $("#history").innerHTML = ""; }
  const q = new URLSearchParams({ limit: 100 });
  if ($("#histKind").value) q.set("kind", $("#histKind").value);
  if ($("#histService").value) q.set("service", $("#histService").value);
  if (histOldest) q.set("before", histOldest);
  let d;
  try { d = await api("events?" + q); } catch (_) { return; }
  if (reset) {
    await fillServiceFilter();
    $("#history").innerHTML = `<thead><tr><th>${t("Time")}</th><th>${t("Event")}</th><th>${t("Service")}</th><th>${t("Request")}</th><th>${t("Details")}</th><th></th></tr></thead><tbody></tbody>`;
  }
  const body = $("#history tbody");
  if (!d.events.length && reset) body.innerHTML = `<tr><td colspan="6" class="muted">${t("No events.")}</td></tr>`;
  body.insertAdjacentHTML("beforeend", d.events.map(eventRow).join(""));
  bindIgnoreButtons(body);
  if (d.events.length) histOldest = d.events[d.events.length - 1].id;
  $("#histMore").classList.toggle("hidden", d.events.length < 100);
}

function eventRow(e) {
  let ev;
  const details = [];
  if (e.kind === "wake") {
    const cls = e.status === "ok" ? "up" : e.status === "timeout" ? "bad" : "waking";
    const txt = e.status === "ok" ? t("woke in {n}s", { n: e.wait_seconds })
      : e.status === "timeout" ? t("timeout after {n}s", { n: e.wait_seconds }) : t("waking");
    ev = `<span class="badge ${cls}">${esc(txt)}</span>`;
    details.push(t("via {source}", { source: esc(t(e.source)) }));
    if (e.client) details.push(t("client {ip}", { ip: esc(e.client) }));
    if (e.proxy) details.push(t("proxy {ip}", { ip: esc(e.proxy_name || e.proxy) }));
    const lb = ledgerBits(e);
    if (lb) details.push(lb);
  } else if (e.kind === "job") {
    const lbl = { ok: "job done", error: "job failed", cancelled: "job cancelled" }[e.status] || "job";
    ev = `<span class="badge ${JOB_BADGE[e.status] || ""}">${esc(t(lbl))}</span>`;
    details.push(esc(e.reason || ""));
  } else if (e.kind === "suppressed") {
    ev = `<span class="badge down">${t("suppressed")}${e.count > 1 ? " ×" + e.count : ""}</span>`;
    details.push(t("rule: {rule}", { rule: esc(t(e.reason)) }));
    if (e.count > 1) details.push(t("last {ago}", { ago: ago(e.last_ts) }));
  } else if (e.kind === "rejected") {
    ev = `<span class="badge bad">${t("unknown host")}</span>`;
    if (e.proxy) details.push(t("from proxy {ip}", { ip: esc(e.proxy_name || e.proxy) }));
  } else if (e.kind === "sleep") {
    ev = e.status === "ok" ? `<span class="badge quiet">${t("went to sleep")}</span>` : `<span class="badge bad">${t("sleep failed")}</span>`;
    details.push(t("via {source}", { source: esc(t(e.source)) }));
    if (e.reason) details.push(esc(e.reason));
  } else if (e.kind === "power") {
    ev = e.status === "up" ? `<span class="badge up">${t("came up")}</span>` : `<span class="badge down">${t("went down")}</span>`;
  } else if (e.kind === "warning") {
    ev = `<span class="badge bad">${t("warning")}</span>`;
    details.push(esc(e.reason));
  } else if (e.kind === "audit") {
    ev = `<span class="badge quiet">${esc(t(AUDIT_LABELS[e.source] || e.source))}</span>`;
    details.push(t("by {user}", { user: esc(e.client || "?") }));
    if (e.reason) details.push(esc(t(e.reason)));
  } else {
    ev = `<span class="badge down">${t("config")}</span>`;
    details.push(esc(e.reason));
  }
  const req = e.host || e.path ? `<div class="mono">${esc(e.host)}${esc(e.path || "")}</div><div class="muted small mono">${esc(e.user_agent || "")}</div>` : "";
  return `<tr><td>${fmtTime(e.ts)}</td><td>${ev}</td><td>${esc(e.service || serverName(e.server))}</td>
    <td>${req}</td><td class="small">${details.join(" · ")}</td>
    <td>${e.kind === "wake" && e.source === "request" ? ignoreButtons(e.path, e.user_agent) : ""}</td></tr>`;
}

const AUDIT_LABELS = { wake: "Wake now", sleep: "Sleep now", keep_awake: "Keep awake", switch: "Switch changed",
  config: "Settings changed", history_clear: "History deleted", test_sleep: "Sleep method tested", power_cycle: "Power cycle",
  auto_sleep: "Auto-sleep", wake_schedule: "Scheduled wake", quiet_hours: "Quiet hours",
  token_add: "Token added", token_revoke: "Token revoked", backup: "Backup downloaded", restore: "Backup restored",
  note: "Note", note_delete: "Note deleted", passkey_add: "Passkey added", passkey_delete: "Passkey deleted", hook: "Webhook",
  job: "Job started", job_cancel: "Job cancelled", quarantine_release: "Quarantine released", disk_check: "Disks checked",
  config_backup: "Config backed up" };
let serverNames = {};
const serverName = (k) => serverNames[k] || k || "";

async function fillServiceFilter() {
  if (servicesForFilter.length) return;
  try {
    const d = await api("overview");
    servicesForFilter = d.servers.flatMap((s) => s.services.map((v) => [v.key, `${v.name} (${s.name})`]));
    d.servers.forEach((s) => { serverNames[s.key] = s.name; });
    const sel = $("#histService"), cur = sel.value;
    sel.innerHTML = `<option value="">${esc(t("All services"))}</option>` +
      servicesForFilter.map(([k, n]) => `<option value="${esc(k)}">${esc(n)}</option>`).join("");
    sel.value = cur;
  } catch (_) { /* ignore */ }
}
$("#histKind").addEventListener("change", () => loadHistory(true));
$("#histService").addEventListener("change", () => loadHistory(true));
$("#histRefresh").addEventListener("click", () => loadHistory(true));
$("#histMore").addEventListener("click", () => loadHistory(false));

// ---------------------------------------------------------- statistics ----
let statsDays = 30;
const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const fmtDay = (iso, long) => new Date(iso + "T12:00:00").toLocaleDateString(locale(), long
  ? { weekday: "short", day: "numeric", month: "short" } : { day: "numeric", month: "numeric" });
const fmtBytes = (b) => (b > 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB");

async function loadStats() {
  let d, tr = null;
  loadTimeline();
  loadLedger();
  renderUsage(overviewMeta.servers);
  const trendsReq = api("trends?months=12").catch(() => null);
  try { d = await api("charts?days=" + statsDays); } catch (err) { $("#charts").innerHTML = `<div class="notice warn">${esc(err.message)}</div>`; return; }
  tr = await trendsReq;
  d.names = { ...(tr ? tr.names : {}), ...d.names };
  const keys = Object.keys(d.servers).filter((k) => k);
  const color = (i) => Charts.seriesColor(i);
  const sum = (arr) => arr.reduce((a, b) => a + b, 0);
  const asTable = $("#statsTable").checked;
  const cards = [];
  const card = (title, body, note = "") => cards.push(`<div class="card chart-card"><h3>${esc(title)}</h3>${note ? `<p class="muted small">${note}</p>` : ""}<div class="chart-body"></div></div>`) && body;
  const bodies = [];

  // 1. wakes per day (status colors: success / timeout)
  const ok = d.days.map((_, i) => sum(keys.map((k) => d.servers[k].wakes_ok[i])));
  const to = d.days.map((_, i) => sum(keys.map((k) => d.servers[k].wakes_timeout[i])));
  const wakeSeries = [{ name: t("Successful"), color: "var(--ok)", values: ok }, { name: t("Timeouts"), color: "var(--bad)", values: to }];
  const notesByDay = {};
  (d.notes || []).forEach((n) => (notesByDay[n.day] = notesByDay[n.day] || []).push((n.server ? `${d.names[n.server] || n.server}: ` : "") + n.text));
  card(t("Wakes per day"));
  bodies.push(asTable
    ? Charts.table([t("Day"), t("Successful"), t("Timeouts")], d.days.map((x, i) => [fmtDay(x, true), ok[i], to[i]]))
    : [Charts.legend(wakeSeries), Charts.bars(d.days, wakeSeries, { fmtLabel: fmtDay, notes: notesByDay })]);

  // 2. awake hours per day, one series per server
  const awake = keys.map((k, i) => ({ name: d.names[k], color: color(i), values: d.servers[k].awake_hours }));
  const anyAwake = awake.some((s) => sum(s.values) > 0);
  card(t("Awake hours per day"), null, anyAwake ? "" : t("Awake hours are recorded from now on (every 30 s)."));
  bodies.push(asTable
    ? Charts.table([t("Day"), ...awake.map((s) => s.name)], d.days.map((x, i) => [fmtDay(x, true), ...awake.map((s) => s.values[i].toFixed(1))]))
    : [Charts.legend(awake), Charts.bars(d.days, awake, { fmt: (v) => (v >= 10 ? v.toFixed(0) : v.toFixed(1)), fmtLabel: fmtDay, unit: " h", notes: notesByDay })]);

  // 3. boot time per wake
  const now = Date.now() / 1000, since = now - statsDays * 86400;
  const boots = keys.map((k, i) => ({ name: d.names[k], color: color(i), points: d.servers[k].boots }));
  card(t("Boot time per wake"));
  bodies.push(asTable
    ? Charts.table([t("Time"), t("Server"), "s"], boots.flatMap((s) => s.points.map((p) => [fmtTime(p[0]), s.name, p[1]])))
    : (boots.some((s) => s.points.length) ? [Charts.legend(boots), Charts.dots(boots, since, now, { unit: " s", fmtTime: fmtTime })] : `<p class="muted">${t("No data in this period yet.")}</p>`));

  // 4. when wakes happen (weekday × hour)
  card(t("When wakes happen"));
  const dn = DAY_NAMES.map((x) => t(x));
  bodies.push(asTable
    ? Charts.table([t("Day"), ...Array.from({ length: 24 }, (_, h) => String(h))], d.by_hour.map((r, i) => [dn[i], ...r]))
    : Charts.heatmap(d.by_hour, dn, { label: (n) => t("{n} wakes", { n }) }));

  // 5. triggers and suppressed polling
  const src = Object.entries(d.sources).sort((a, b) => b[1] - a[1]);
  card(t("Wake triggers"));
  bodies.push(src.length ? Charts.table([t("Source"), t("Wakes")], src.map(([k, n]) => [t(k), n])) : `<p class="muted">${t("No data in this period yet.")}</p>`);
  card(t("Suppressed requests per day"));
  const supp = [{ name: t("Suppressed"), color: "var(--series-1)", values: d.suppressed }];
  bodies.push(asTable
    ? Charts.table([t("Day"), t("Suppressed")], d.days.map((x, i) => [fmtDay(x, true), d.suppressed[i]]))
    : Charts.bars(d.days, supp, { fmtLabel: fmtDay }));

  // 6. energy (Home Assistant power sensor)
  const ekeys = Object.keys(d.energy || {});
  const cur = d.currency || "";
  if (ekeys.length) {
    const es = ekeys.map((k, i) => ({ name: d.names[k] || k, color: color(keys.indexOf(k) >= 0 ? keys.indexOf(k) : i), values: d.energy[k].kwh }));
    card(t("Energy (kWh per day)"));
    bodies.push(asTable
      ? Charts.table([t("Day"), ...es.map((x) => x.name)], d.days.map((x, i) => [fmtDay(x, true), ...es.map((e) => e.values[i].toFixed(2))]))
      : [Charts.legend(es), Charts.bars(d.days, es, { fmt: (v) => (v >= 10 ? v.toFixed(0) : v.toFixed(1)), fmtLabel: fmtDay, unit: " kWh" })]);
    let kwh = 0, saved = 0, anySaved = false, cost = 0, savedCost = 0;
    const avgW = [];
    ekeys.forEach((k) => {
      const e = d.energy[k]; kwh += e.total_kwh; cost += e.total_cost || 0;
      if (e.saved_kwh != null) { saved += e.saved_kwh; savedCost += e.saved_cost || 0; anySaved = true; }
      if (e.avg_awake_w) avgW.push(`${d.names[k] || k}: ${Math.round(e.avg_awake_w)} W`);
    });
    const priced = d.price_per_kwh || d.price_sensor;
    const tiles = [[kwh.toFixed(1) + " kWh", t("Energy in this period")]];
    if (priced) tiles.push([cost.toFixed(2) + " " + cur, t(d.price_sensor ? "Cost (dynamic price)" : "Cost")]);
    if (anySaved) tiles.push([priced ? `${savedCost.toFixed(2)} ${cur}` : saved.toFixed(1) + " kWh", t("Saved by sleeping")]);
    if (avgW.length) tiles.push([avgW.join(" · "), t("Ø power when awake")]);
    $("#energyTiles").innerHTML = tiles.map(([v, l]) => `<div class="stat"><div class="v">${esc(v)}</div><div class="l">${esc(l)}</div></div>`).join("");
  } else {
    $("#energyTiles").innerHTML = "";
  }

  // 7. boot time trend per month (daily summaries, so it reaches back past the raw events)
  if (tr) {
    const tkeys = Object.keys(tr.servers);
    const fmtMonth = (m, long) => new Date(m + "-15T12:00:00").toLocaleDateString(locale(), long ? { month: "long", year: "numeric" } : { month: "short" });
    const ts = tkeys.map((k, i) => ({ name: d.names[k] || k, color: color(keys.indexOf(k) >= 0 ? keys.indexOf(k) : i), values: tr.servers[k].boot_avg }));
    const has = ts.some((s) => s.values.some((v) => v != null));
    card(t("Boot time trend (monthly average)"), null, has ? t("Rising boot times can mean a failing disk, updates or a slow BIOS.") : "");
    bodies.push(!has ? `<p class="muted">${t("No data in this period yet.")}</p>` : asTable
      ? Charts.table([t("Month"), ...ts.map((s) => s.name + " (s)"), ...tkeys.map((k) => (d.names[k] || k) + " " + t("timeouts") + " %")],
        tr.months.map((m, i) => [fmtMonth(m, true), ...ts.map((s) => s.values[i] ?? "–"), ...tkeys.map((k) => tr.servers[k].timeout_rate[i] ?? "–")]))
      : [Charts.legend(ts), Charts.lines(tr.months, ts, { unit: " s", fmtLabel: fmtMonth })]);
  }

  // 8. who wakes the servers
  card(t("Who wakes the servers"));
  bodies.push((d.clients || []).length
    ? Charts.table([t("App"), t("Client"), t("Wakes"), t("Last")], d.clients.map((c) => [c.app || "–", c.client || "–", c.count, ago(c.last)]))
    : `<p class="muted">${t("No data in this period yet.")}</p>`);

  Charts.hideTip();
  $("#charts").innerHTML = cards.join("");
  $$("#charts .chart-body").forEach((el, i) => {
    const b = bodies[i];
    (Array.isArray(b) ? b : [b]).forEach((part) => {
      if (typeof part === "string") el.insertAdjacentHTML("beforeend", part); else el.appendChild(part);
    });
  });
  if (isAdmin()) loadStorage();
}

// ------------------------------------------------------------ timeline ----
const isoDay = (date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
async function loadTimeline() {
  const input = $("#tlDay");
  if (!input.value) input.value = isoDay(new Date());
  input.max = isoDay(new Date());
  let d;
  try { d = await api("timeline?day=" + input.value); } catch (err) { $("#timeline").innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
  const keys = [...new Set([...Object.keys(d.names), ...Object.keys(d.intervals), ...d.events.map((e) => e.server).filter(Boolean)])];
  if (!keys.length) { $("#timeline").innerHTML = `<p class="muted">${t("No data in this period yet.")}</p>`; return; }
  const rows = keys.map((k, i) => ({
    name: d.names[k] || k, color: Charts.seriesColor(i), intervals: d.intervals[k] || [],
    marks: d.events.filter((e) => e.server === k).map((e) => {
      let what;
      if (e.kind === "wake") {
        what = e.status === "timeout" ? t("Wake – timeout") : t("Wake");
        if (e.seconds != null && e.status === "ok") what += ` · ${t("up after {n}s", { n: e.seconds })}`;
      } else if (e.kind === "sleep") what = e.status === "ok" ? t("went to sleep") : t("sleep failed");
      else what = t("warning");
      const by = e.kind === "warning" ? e.reason : [e.service, e.app, e.client, e.source && e.source !== "request" ? t(e.source) : ""].filter(Boolean).join(" · ");
      return { ts: e.ts, kind: e.kind + (e.status === "timeout" ? " timeout" : ""),
        html: `<div class="tip-h">${esc(fmtClockShort(e.ts))}</div><b>${esc(what)}</b>${by ? "<br>" + esc(by) : ""}` };
    }),
  }));
  Charts.hideTip();
  const holder = $("#timeline");
  holder.innerHTML = "";
  holder.appendChild(Charts.timeline(rows, d.start, d.end, { fmtClock: fmtClockShort }));
  const awake = rows.map((r) => `${r.name}: ${(r.intervals.reduce((a, [x, y]) => a + (y - x), 0) / 3600).toFixed(1)} h`).join(" · ");
  holder.insertAdjacentHTML("beforeend", `<p class="muted small">${esc(t("Awake"))}: ${esc(awake)} · ${esc(t("{n} wakes", { n: d.events.filter((e) => e.kind === "wake").length }))}</p>`);
  renderDayNotes(d);
}
function renderDayNotes(d) {
  const sel = $("#noteServer"), keep = sel.value;
  sel.innerHTML = `<option value="">${esc(t("All servers"))}</option>` + Object.entries(d.names).map(([k, n]) => `<option value="${esc(k)}">${esc(n)}</option>`).join("");
  sel.value = keep;
  $("#dayNotes").innerHTML = (d.notes || []).map((n) => `<div class="note"><span class="note-icon">✎</span>
    ${n.server ? `<b>${esc(d.names[n.server] || n.server)}:</b> ` : ""}${esc(n.text)} <span class="muted small">${esc(n.author || "")}</span>
    ${isAdmin() ? `<button type="button" class="small ghost danger" data-note-del="${n.id}">×</button>` : ""}</div>`).join("");
  $$("[data-note-del]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm(t("Delete this note?"))) return;
    await api("notes/" + b.dataset.noteDel, { method: "DELETE" }).catch((err) => toast(err.message));
    loadStats();
  }));
}
$("#addNote").addEventListener("click", async () => {
  const text = $("#noteText").value.trim();
  if (!text) return;
  try {
    await api("notes", { method: "POST", body: { day: $("#tlDay").value || isoDay(new Date()), text, server: $("#noteServer").value } });
    $("#noteText").value = "";
    loadStats();
  } catch (err) { toast(err.message); }
});
function shiftDay(n) {
  const input = $("#tlDay");
  const day = new Date((input.value || isoDay(new Date())) + "T12:00:00");
  day.setDate(day.getDate() + n);
  if (day > new Date()) return;
  input.value = isoDay(day);
  loadTimeline();
}
$("#tlPrev").addEventListener("click", () => shiftDay(-1));
$("#tlNext").addEventListener("click", () => shiftDay(1));
$("#tlDay").addEventListener("change", loadTimeline);

$("#reportPreview").addEventListener("click", async () => {
  const out = $("#reportText");
  try {
    const d = await api("report", { method: "POST", body: { period: "week", lang } });
    out.textContent = `${d.from} – ${d.to}\n\n${d.summary}`;
  } catch (err) { out.textContent = err.message; }
  out.classList.remove("hidden");
});

async function loadStorage() {
  try {
    const i = await api("history/info");
    const limits = [i.retention_days ? t("kept {d} days", { d: i.retention_days }) : t("no time limit"),
      i.max_size_mb ? t("max. {mb} MB", { mb: i.max_size_mb }) : t("no size limit")];
    $("#storageInfo").innerHTML = `${esc(t("{rows} entries · {size} · oldest {date}", {
      rows: i.rows, size: fmtBytes(i.size_bytes), date: i.oldest ? new Date(i.oldest * 1000).toLocaleDateString(locale()) : "–" }))}<br>
      <span class="muted">${esc(limits.join(" · "))}${i.path ? ` · <span class="mono">${esc(i.path)}</span>` : ""}</span>`;
  } catch (_) { /* ignore */ }
}

$$("#statsRange button").forEach((b) => b.addEventListener("click", () => {
  statsDays = Number(b.dataset.days);
  $$("#statsRange button").forEach((o) => o.classList.toggle("active", o === b));
  loadStats();
}));
$("#statsTable").addEventListener("change", loadStats);
$("#clearHistory").addEventListener("click", async () => {
  if (!confirm(t("Delete these history entries?"))) return;
  try {
    const d = await api("history/clear", { method: "POST", body: { kind: $("#clearKind").value || null } });
    toast(t("{n} entries deleted", { n: d.removed }));
    loadStats();
  } catch (err) { toast(err.message); }
});

// ---------------------------------------------------------------- logs ----
const LEVELS = { DEBUG: 10, INFO: 20, WARNING: 30, ERROR: 40, CRITICAL: 50 };
async function pollLogs() {
  try {
    const d = await api("logs?after=" + logSeq);
    if (d.lines.length) {
      logSeq = d.lines[d.lines.length - 1].seq;
      logLines = logLines.concat(d.lines).slice(-3000);
      renderLogs();
    }
  } catch (_) { /* ignore */ }
}

function renderLogs() {
  const f = $("#logFilter").value.toLowerCase();
  const min = LEVELS[$("#logLevel").value] || 0;
  const el = $("#logs");
  const lines = logLines.filter((l) => (LEVELS[l.level] || 0) >= min && (!f || l.msg.toLowerCase().includes(f)));
  el.innerHTML = lines.length
    ? lines.map((l) => `<span class="t">${fmtClock(l.ts)}</span> <span class="${l.level}">${l.level.padEnd(7)} ${esc(l.msg)}</span>`).join("\n")
    : `<span class="t">${t("No log lines yet.")}</span>`;
  if ($("#logFollow").checked) el.scrollTop = el.scrollHeight;
}
$("#logFilter").addEventListener("input", renderLogs);
$("#logLevel").addEventListener("change", renderLogs);
$("#logClear").addEventListener("click", () => { logLines = []; renderLogs(); });

// ------------------------------------------------------------ settings ----
async function loadSettings() {
  $("#saveError").textContent = "";
  let d;
  try { d = await api("config"); } catch (err) { $("#settingsNotice").innerHTML = `<div class="notice warn">${esc(err.message)}</div>`; return; }
  defaults = d.defaults || {};
  $("#configPath").textContent = d.path;
  $("#settingsNotice").innerHTML = d.writable ? ""
    : `<div class="notice warn">${t("The config file is read-only – mount it without <code>:ro</code> to save changes here.")}</div>`;
  $("#saveBtn").disabled = !d.writable;
  renderConfig(d.config);
  setFormBase();
  renderBackupStatus(d.backup);
  loadTokens(); loadPasskeys();
}

function renderBackupStatus(b) {
  const el = $("#bkStatus");
  if (!b) { el.textContent = ""; return; }
  el.innerHTML = b.ok ? `<span class="ok-text">${esc(t("Last backup {ago}: {r}", { ago: ago(b.ts), r: b.result === "unchanged" ? t("unchanged") : b.result }))}</span>`
    : `<span class="error">${esc(t("Last backup {ago} failed: {e}", { ago: ago(b.ts), e: b.error }))}</span>`;
}
function renderDnsStatus(st) {
  const el = $("#dnsStatus");
  if (!st) { el.textContent = ""; return; }
  if (st.ok === false) { el.innerHTML = `<span class="error">${esc(st.error)}</span>`; return; }
  const hit = st.last_hit ? t("last wake from {host} ({client}) {ago}", { host: st.last_hit.host, client: st.last_hit.client, ago: ago(st.last_hit.ts) }) : t("no wake from a lookup yet");
  el.innerHTML = st.ok ? `<span class="ok-text">${esc(t("Connected"))}</span> <span class="muted">· ${esc(hit)}</span>` : "";
}
$("#dnsTest").addEventListener("click", async (e) => {
  e.target.disabled = true;
  $("#dnsStatus").textContent = t("Checking…");
  try {
    const d = await api("dns/test", { method: "POST", body: JSON.stringify({ type: $("#dnsType").value, url: $("#dnsUrl").value.trim(), username: $("#dnsUser").value.trim(),
      password: $("#dnsPass").value, interval_seconds: Number($("#dnsInterval").value) || 5 }) });
    $("#dnsStatus").innerHTML = `<span class="ok-text">${esc(t("Connected: {n} lookups in the log, {m} for your services", { n: d.entries, m: d.matching }))}</span>`
      + (d.hosts.length ? ` <span class="muted mono">${esc(d.hosts.join(", "))}</span>` : "");
  } catch (err) { $("#dnsStatus").innerHTML = `<span class="error">${esc(err.message)}</span>`; }
  e.target.disabled = false;
});

// Job templates: insert a ready-made job into the jobs YAML.
let jobTemplates = [];
async function fillTemplates(servers) {
  $("#tplServer").innerHTML = servers.map((k) => `<option value="${esc(k)}">${esc(serverName(k))}</option>`).join("");
  try { jobTemplates = (await api("job-templates")).templates; } catch (_) { jobTemplates = []; }
  $("#tplPick").innerHTML = jobTemplates.map((x) => `<option value="${esc(x.key)}">${esc(t(x.name))}</option>`).join("");
  showTemplate();
}
function showTemplate() {
  const tp = jobTemplates.find((x) => x.key === $("#tplPick").value);
  $("#tplDesc").textContent = tp ? t(tp.description) : "";
}
$("#tplPick").addEventListener("change", showTemplate);
$("#tplAdd").addEventListener("click", async () => {
  const server = $("#tplServer").value;
  let list;
  try { list = (await api(`job-templates?server=${encodeURIComponent(server)}`)).templates; } catch (err) { toast(err.message); return; }
  const tp = list.find((x) => x.key === $("#tplPick").value);
  if (!tp) return;
  const area = $("#jobsYaml");
  let key = tp.key, n = 2;
  while (new RegExp(`^${key}:`, "m").test(area.value)) key = `${tp.key}_${n++}`;
  const text = tp.yaml.replace(new RegExp(`^${tp.key}:`), `${key}:`);
  area.value = (area.value.trim() ? area.value.replace(/\s*$/, "\n") : "") + text;
  area.dispatchEvent(new Event("input", { bubbles: true }));
  area.focus();
  toast(t("Template added – fill in the placeholders (KEY, URLs) and save"));
});

$("#bkNow").addEventListener("click", async (e) => {
  e.target.disabled = true;
  $("#bkStatus").textContent = t("Saving…");
  try { const d = await api("config/backup", { method: "POST" }); renderBackupStatus(d); }
  catch (err) { $("#bkStatus").innerHTML = `<span class="error">${esc(err.message)}</span>`; }
  e.target.disabled = false;
});

// ------------------------------------------------------- API tokens ----
const SCOPE_HELP = { status: "read status", wake: "wake via /check", metrics: "Prometheus", control: "wake, sleep, switches (HA integration)",
  hook: "webhook (Sonarr, Radarr)", relay: "wake relay", peer: "second instance" };
async function loadTokens() {
  let d;
  try { d = await api("tokens"); } catch (err) { $("#tokenList").innerHTML = `<tbody><tr><td class="error">${esc(err.message)}</td></tr></tbody>`; return; }
  if (!$("#tokenScopes").children.length)
    $("#tokenScopes").innerHTML = d.scopes.map((sc) => `<label class="check" title="${esc(t(SCOPE_HELP[sc] || sc))}"><input type="checkbox" value="${sc}"> <span class="mono">${sc}</span> <span class="muted small">${esc(t(SCOPE_HELP[sc] || ""))}</span></label>`).join("");
  $("#tokenList").innerHTML = (d.tokens.length
    ? `<thead><tr><th>${t("Name")}</th><th>${t("Permissions")}</th><th>${t("Last used")}</th><th></th></tr></thead><tbody>` +
      d.tokens.map((x) => `<tr><td><b>${esc(x.name)}</b> <span class="muted mono">${esc(x.hint)}</span></td><td class="mono">${esc(x.scopes.join(", "))}</td>
        <td>${x.last_used ? ago(x.last_used) : "–"}</td><td><button type="button" class="small ghost danger" data-revoke="${esc(x.name)}">${t("Revoke")}</button></td></tr>`).join("") + "</tbody>"
    : `<tbody><tr><td class="muted">${t("No tokens yet.")}</td></tr></tbody>`) +
    (d.legacy ? `<tfoot><tr><td colspan="4" class="muted small">${t("The old api_token (WAKE_API_TOKEN) is set as well and may do everything.")}</td></tr></tfoot>` : "");
  $$("[data-revoke]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm(t("Revoke the token {name}? Scripts using it stop working.", { name: b.dataset.revoke }))) return;
    try { await api("tokens/" + encodeURIComponent(b.dataset.revoke), { method: "DELETE" }); toast(t("Token revoked")); } catch (err) { toast(err.message); }
    loadTokens();
  }));
}
$("#createToken").addEventListener("click", async () => {
  const scopes = $$("#tokenScopes input:checked").map((c) => c.value);
  try {
    const d = await api("tokens", { method: "POST", body: { name: $("#tokenName").value.trim(), scopes } });
    $("#tokenResult").innerHTML = `${esc(t("Copy it now – it is not shown again:"))} <code class="token-value">${esc(d.token)}</code>`;
    $("#tokenName").value = "";
    $$("#tokenScopes input").forEach((c) => { c.checked = false; });
    loadTokens();
  } catch (err) { $("#tokenResult").innerHTML = `<span class="error">${esc(err.message)}</span>`; }
});

// ---------------------------------------------------------- passkeys ----
async function loadPasskeys() {
  let d;
  try { d = await api("passkeys"); } catch (_) { return; }
  $("#addPasskey").disabled = !d.available;
  $("#passkeyList").innerHTML = !d.available ? `<tbody><tr><td class="muted">${t("Passkeys are only available with the password login (DASHBOARD_PASSWORD).")}</td></tr></tbody>`
    : d.passkeys.length ? `<thead><tr><th>${t("Name")}</th><th>${t("Created")}</th><th>${t("Last used")}</th><th></th></tr></thead><tbody>` +
      d.passkeys.map((p) => `<tr><td>${esc(p.name)}</td><td>${fmtTime(p.created)}</td><td>${p.last_used ? ago(p.last_used) : "–"}</td>
        <td><button type="button" class="small ghost danger" data-pk-del="${esc(p.id)}" data-name="${esc(p.name)}">${t("Remove")}</button></td></tr>`).join("") + "</tbody>"
      : `<tbody><tr><td class="muted">${t("No passkeys yet.")}</td></tr></tbody>`;
  $$("[data-pk-del]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm(t("Delete passkey {name}?", { name: b.dataset.name }))) return;
    await api("passkeys/" + encodeURIComponent(b.dataset.pkDel), { method: "DELETE" }).catch((err) => toast(err.message));
    loadPasskeys();
  }));
}
$("#addPasskey").addEventListener("click", async () => {
  const out = $("#passkeyResult");
  out.textContent = "";
  if (!window.isSecureContext || !navigator.credentials) { out.textContent = t("Passkeys need HTTPS (or localhost)."); return; }
  try {
    const o = await rawApi("passkeys/register/options");
    const cred = await navigator.credentials.create({ publicKey: { ...o, challenge: b64u.dec(o.challenge), user: { ...o.user, id: b64u.dec(o.user.id) },
      excludeCredentials: (o.excludeCredentials || []).map((c) => ({ ...c, id: b64u.dec(c.id) })) } });
    await api("passkeys/register", { method: "POST", body: { credential: credentialJSON(cred), name: $("#passkeyName").value.trim() } });
    $("#passkeyName").value = "";
    toast(t("Passkey added"));
    loadPasskeys();
  } catch (err) { out.innerHTML = `<span class="error">${esc(err.name === "NotAllowedError" ? t("Passkey sign-in was cancelled.") : err.message)}</span>`; }
});

// ------------------------------------------------------------ backup ----
$("#restoreFile").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  const what = $("#restoreWhat").value;
  const label = { all: t("config and history"), config: t("Only the config"), history: t("Only the history") }[what];
  if (!confirm(t("Restore this backup? The current {what} is replaced.", { what: label }))) return;
  const form = new FormData();
  form.append("file", file); form.append("what", what);
  const res = await fetch("api/restore", { method: "POST", body: form, headers: { "X-Requested-With": "wake-dashboard" }, credentials: "same-origin" });
  const d = await res.json().catch(() => ({}));
  $("#restoreResult").innerHTML = res.ok ? esc(t("Restored: {what}", { what: d.restored.join(", ") })) : `<span class="error">${esc(t(d.error || res.statusText))}</span>`;
  if (res.ok) loadSettings();
});

function renderConfig(cfg) {
  const holder = $("#serverForms");
  holder.innerHTML = "";
  Object.entries(cfg.servers || {}).forEach(([key, s]) => holder.appendChild(serverForm(key, s)));
  $("#ignorePaths").value = (cfg.forward_auth.ignore_wake_paths || []).join("\n");
  $("#ignoreUAs").value = (cfg.forward_auth.ignore_wake_user_agents || []).join("\n");
  $("#waitingPage").checked = cfg.forward_auth.waiting_page !== false;
  $("#waitTitle").value = cfg.forward_auth.waiting_page_title || "";
  $("#waitText").value = cfg.forward_auth.waiting_page_text || "";
  $("#waitLogo").value = cfg.forward_auth.waiting_page_logo || "";
  const prim = cfg.primary || {};
  $("#primaryUrl").value = prim.url || ""; $("#primaryToken").value = prim.token || ""; $("#primaryName").value = prim.name || "";
  $("#groupServers").value = Object.entries((cfg.dashboard || {}).group_servers || {}).map(([g, v]) => `${g}: ${v.join(", ")}`).join("\n");
  $("#updateCheck").checked = !!cfg.update_check;
  $("#falseWakeRequests").value = cfg.forward_auth.false_wake_requests ?? 3;
  const q = cfg.forward_auth.quarantine || {};
  $("#qAfter").value = q.after || ""; $("#qDays").value = q.after ? (q.days ?? 7) : ""; $("#qHours").value = q.after ? (q.hours ?? 24) : "";
  $("#clientNames").value = Object.entries(cfg.forward_auth.client_names || {}).map(([ip, name]) => `${ip} = ${name}`).join("\n");
  const act = (cfg.notifications || {}).actions || {};
  $("#actUrl").value = act.url || ""; $("#actToken").value = act.token || "";
  const dn = cfg.dns_prewake || {};
  $("#dnsType").value = dn.type || "adguard"; $("#dnsUrl").value = dn.url || ""; $("#dnsUser").value = dn.username || ""; $("#dnsPass").value = dn.password || "";
  $("#dnsClients").value = (dn.clients || []).join(", "); $("#dnsIgnore").value = (dn.ignore_clients || []).join(", ");
  $("#dnsInterval").value = dn.url && Number(dn.interval_seconds) !== 5 ? dn.interval_seconds : "";
  renderDnsStatus(overviewMeta.dns);
  fillTemplates(Object.keys(cfg.servers || {}));
  const fam = cfg.family_page || {};
  $("#famEnabled").checked = !!fam.enabled; $("#famTitle").value = fam.title || "";
  $("#famServers").value = (fam.servers || []).join(", "); $("#famNetworks").value = (fam.networks || []).join(", ");
  $("#famProxies").value = (fam.trusted_proxies || []).join(", "); $("#famAllowWake").checked = fam.allow_wake !== false;
  $("#famLink").innerHTML = fam.enabled ? `${esc(t("Open it at"))} <a href="family" target="_blank" rel="noopener">${esc(location.origin + location.pathname.replace(/[^/]*$/, ""))}family</a>` : "";
  const bk = cfg.config_backup || {};
  $("#bkRepo").value = bk.repo || ""; $("#bkToken").value = bk.token || ""; $("#bkBranch").value = bk.repo ? (bk.branch || "main") : "";
  $("#bkPath").value = bk.repo ? (bk.path || "config.yaml") : ""; $("#bkSecrets").checked = !!bk.secrets;
  $("#jobsYaml").value = cfg.jobs_yaml || "";
  $("#wakeLimit").value = cfg.forward_auth.wake_limit_per_day || "";
  const gqe = cfg.forward_auth.quiet_hours_except || {};
  $("#qeProxies").value = (gqe.proxies || []).join(", "); $("#qeClients").value = (gqe.clients || []).join(", ");
  $("#proxies").value = Object.entries(cfg.proxies || {}).map(([ip, name]) => `${ip} = ${name}`).join("\n");
  const n = cfg.notifications || {};
  $$("[data-n]").forEach((c) => { c.checked = !!n[c.dataset.n]; });
  $("#notifyLang").value = (n.targets || []).length ? (n.language || "en") : lang;
  $("#targets").innerHTML = "";
  (n.targets || []).forEach((tg) => $("#targets").appendChild(targetRow(tg)));
  $("#notifyResult").textContent = "";
  const ha = cfg.homeassistant || {};
  $("#haUrl").value = ha.url || ""; $("#haToken").value = ha.token || ""; $("#haResult").textContent = "";
  const mq = cfg.mqtt || {};
  $("#mqttEnabled").checked = !!mq.enabled && !!mq.host;
  $("#mqttHost").value = mq.host || ""; $("#mqttPort").value = mq.port || ""; $("#mqttUser").value = mq.username || "";
  $("#mqttPassword").value = mq.password || ""; $("#mqttTls").checked = !!mq.tls;
  $("#mqttPrefix").value = mq.discovery_prefix || ""; $("#mqttBase").value = mq.base_topic || "";
  $("#mqttResult").textContent = "";
  const h = cfg.history || {};
  $("#histDays").value = h.retention_days ?? 90; $("#histSize").value = h.max_size_mb ?? 0;
  const en = cfg.energy || {};
  $("#energyPrice").value = en.price_per_kwh || ""; $("#energyCurrency").value = en.currency || "€";
  $("#priceSensor").value = en.price_sensor || "";
  const ups = cfg.ups || {};
  $("#upsEntity").value = ups.entity_id || ""; $("#upsState").value = ups.entity_id ? (ups.state || "on") : "";
  $("#upsDelay").value = ups.entity_id ? (ups.delay_minutes ?? 2) : ""; $("#upsServers").value = (ups.servers || []).join(", ");
  $("#bootFactor").value = (cfg.boot_warning || {}).factor || "";
  const r = cfg.reports || {};
  $("#repWeekly").checked = !!r.weekly; $("#repMonthly").checked = !!r.monthly;
  $("#repWeekday").value = (r.weekday || "mon").slice(0, 3).toLowerCase(); $("#repTime").value = r.time || "08:00";
  const pr = cfg.presence || {};
  $("#presEntities").value = (pr.entities || []).join("\n");
  $("#presAway").value = pr.away_idle_minutes || ""; $("#presArrive").value = (pr.wake_on_arrival || []).join(", ");
}

function collectGlobal() {
  const num = (id) => ($(id).value.trim() === "" ? undefined : Number($(id).value));
  const mqtt = { enabled: $("#mqttEnabled").checked, host: $("#mqttHost").value.trim(), port: num("#mqttPort"),
    username: $("#mqttUser").value.trim(), password: $("#mqttPassword").value, tls: $("#mqttTls").checked,
    discovery_prefix: $("#mqttPrefix").value.trim(), base_topic: $("#mqttBase").value.trim() };
  return {
    homeassistant: { url: $("#haUrl").value.trim(), token: $("#haToken").value.trim() },
    mqtt,
    history: { retention_days: num("#histDays") ?? 90, max_size_mb: num("#histSize") ?? 0 },
    energy: { price_per_kwh: num("#energyPrice") ?? 0, currency: $("#energyCurrency").value.trim() || "€",
      price_sensor: $("#priceSensor").value.trim() },
    ups: { entity_id: $("#upsEntity").value.trim(), state: $("#upsState").value.trim() || "on", delay_minutes: num("#upsDelay") ?? 2,
      servers: $("#upsServers").value.split(/[\s,]+/).map((x) => x.toLowerCase()).filter(Boolean) },
    boot_warning: { factor: num("#bootFactor") ?? 0 },
    reports: { weekly: $("#repWeekly").checked, monthly: $("#repMonthly").checked, weekday: $("#repWeekday").value, time: $("#repTime").value.trim() || "08:00" },
    presence: { entities: splitLines($("#presEntities").value), away_idle_minutes: num("#presAway") ?? 0,
      wake_on_arrival: $("#presArrive").value.split(/[\s,]+/).map((x) => x.toLowerCase()).filter(Boolean) },
  };
}

function targetRow(tg = {}) {
  const tr = document.createElement("tr");
  tr.innerHTML = `<td><select data-t="type">${["ntfy", "gotify", "discord", "webhook"].map((x) =>
      `<option value="${x}" ${tg.type === x ? "selected" : ""}>${x}</option>`).join("")}</select></td>
    <td><input data-t="url" value="${esc(tg.url || "")}" placeholder="https://ntfy.sh/my-topic"></td>
    <td><input data-t="token" value="${esc(tg.token || "")}" autocomplete="off"></td>
    <td><button type="button" class="small ghost danger">${t("Remove")}</button></td>`;
  $("button", tr).addEventListener("click", () => tr.remove());
  return tr;
}

function collectNotifications() {
  const n = { language: $("#notifyLang").value, targets: [] };
  $$("[data-n]").forEach((c) => { n[c.dataset.n] = c.checked; });
  $$("#targets tr").forEach((tr) => {
    const g = (f) => $(`[data-t="${f}"]`, tr).value.trim();
    if (g("url")) n.targets.push({ type: g("type"), url: g("url"), token: g("token") });
  });
  return n;
}

function serverForm(key, s) {
  const node = $("#serverTpl").content.firstElementChild.cloneNode(true);
  translateTree(node);
  const set = (f, v) => { const i = $(`[data-f="${f}"]`, node); if (i) i.value = v ?? ""; };
  set("key", key); set("name", s.name); set("mac", s.mac); set("ip", s.ip);
  set("quiet_hours", (s.quiet_hours || []).join("\n"));
  const qe = s.quiet_hours_except || {};
  set("quiet_hours_except.proxies", (qe.proxies || []).join(", "));
  set("quiet_hours_except.clients", (qe.clients || []).join(", "));
  set("wake_schedule", (s.wake_schedule || []).join("\n"));
  set("depends_on", (s.depends_on || []).join(", "));
  set("awake_warning_hours", s.awake_warning_hours || "");
  set("auto_sleep.idle_minutes", (s.auto_sleep || {}).idle_minutes || "");
  set("wake_method", s.wake_method || "wol");
  ["service", "entity_id"].forEach((f) => set("ha_wake." + f, (s.ha_wake || {})[f]));
  SLEEP_FIELDS.forEach((f) => set("sleep." + f, (s.sleep || {})[f]));
  SERVER_FIELDS.forEach((f) => { set(f, s[f]); $(`[data-f="${f}"]`, node).placeholder = defaults[f] ?? ""; });
  set("power_sensor", s.power_sensor); set("awake_above_watts", s.awake_above_watts || "");
  ["url", "token"].forEach((f) => set("wake_relay." + f, (s.wake_relay || {})[f]));
  const cal = s.calendar || {};
  set("calendar.entity_id", cal.entity_id); set("calendar.before_minutes", cal.entity_id ? cal.before_minutes : "");
  set("calendar.match", cal.match);
  set("backup_windows", (s.backup_windows || []).join("\n"));
  const pc = s.power_cycle || {};
  set("power_cycle.entity_id", pc.entity_id);
  set("power_cycle.off_seconds", pc.entity_id && Number(pc.off_seconds) !== 15 ? pc.off_seconds : "");
  set("power_cycle.max_per_day", pc.entity_id && Number(pc.max_per_day) !== 1 ? pc.max_per_day : "");
  const sm = s.smart || {};
  $('[data-f="smart.enabled"]', node).checked = !!sm.enabled;
  $('[data-f="smart.sudo"]', node).checked = !!sm.sudo;
  set("smart.devices", (sm.devices || []).join(", "));
  set("smart.min_hours", sm.enabled && Number(sm.min_hours) !== 12 ? sm.min_hours : "");
  const pr = s.predict || {};
  $('[data-f="predict.enabled"]', node).checked = !!pr.enabled;
  $('[data-f="predict.prewake"]', node).checked = pr.prewake !== false;
  set("predict.lead_minutes", pr.enabled && Number(pr.lead_minutes) !== 10 ? pr.lead_minutes : "");
  set("predict.early_sleep_minutes", Number(pr.early_sleep_minutes) ? pr.early_sleep_minutes : "");
  set("predict.min_share", pr.enabled && Number(pr.min_share) !== 0.5 ? Math.round(Number(pr.min_share) * 100) : "");
  set("predict.weeks", pr.enabled && Number(pr.weeks) !== 6 ? pr.weeks : "");
  $(".check-disks", node).addEventListener("click", async (e) => {
    const out = $(".disk-result", node);
    const k = $('[data-f="key"]', node).value.trim().toLowerCase();
    e.target.disabled = true; out.textContent = t("Checking…");
    try {
      const d = await api(`server/${encodeURIComponent(k)}/disks`, { method: "POST" });
      const r = d.result;
      out.innerHTML = r.ok ? `<span class="ok-text">${esc(t("{n} disks OK", { n: r.disks.length }))}</span>`
        : `<span class="error">${esc((r.warnings || []).join("; ") || r.error)}</span>`;
    } catch (err) { out.innerHTML = `<span class="error">${esc(err.message)}</span>`; }
    e.target.disabled = false;
  });
  const busyBody = $(".busy-table tbody", node);
  (s.busy_checks || []).forEach((c) => busyBody.appendChild(busyRow(c)));
  $(".add-busy", node).addEventListener("click", () => busyBody.appendChild(busyRow({ type: "jellyfin" })));
  if (s.power_sensor || cal.entity_id || (s.backup_windows || []).length || (s.busy_checks || []).length || (s.wake_relay || {}).url || pc.entity_id || sm.enabled)
    $("details.pr4", node).open = true;
  const syncPower = () => {
    const m = $('[data-f="sleep.method"]', node).value;
    $$(".sleep-opts", node).forEach((g) => g.classList.toggle("hidden", g.dataset.for !== m));
    $(".sleep-test", node).classList.toggle("hidden", !m);
    const ha = $('[data-f="wake_method"]', node).value !== "wol";
    $$(".ha-wake", node).forEach((g) => g.classList.toggle("hidden", !ha));
  };
  $('[data-f="sleep.method"]', node).addEventListener("change", syncPower);
  $('[data-f="wake_method"]', node).addEventListener("change", syncPower);
  syncPower();
  const title = $(".server-title", node);
  title.dataset.dyn = "";
  title.textContent = s.name || key || t("New server");
  $("[data-f=name]", node).addEventListener("input", (e) => { title.textContent = e.target.value || t("Server"); });
  const tbody = $(".services-table tbody", node);
  Object.entries(s.services || {}).forEach(([k, v]) => tbody.appendChild(serviceRow(k, v)));
  $(".add-service", node).addEventListener("click", () => tbody.appendChild(serviceRow("", { hosts: [] })));
  $(".test-server", node).addEventListener("click", (e) => testServer(node, e.target));
  $(".test-sleep", node).addEventListener("click", (e) => testSleep(node, e.target));
  $(".remove-server", node).addEventListener("click", () => {
    if ($$(".server-form").length <= 1) { toast(t("At least one server is required")); return; }
    if (confirm(t("Remove this server and its services?"))) node.remove();
  });
  return node;
}

function serviceRow(key, v) {
  const tr = document.createElement("tr");
  tr.innerHTML = `<td><input data-s="key" required pattern="[a-z0-9][a-z0-9_.\\-]*" value="${esc(key)}"></td>
    <td><input data-s="name" value="${esc(v.name || "")}"></td>
    <td><input data-s="port" type="number" min="1" max="65535" required value="${esc(v.port || "")}" style="width:90px"></td>
    <td><input data-s="hosts" value="${esc((v.hosts || []).join(", "))}" placeholder="jellyfin.example.com"></td>
    <td><input data-s="health_path" value="${esc(v.health_path || "")}" placeholder="/health" style="width:110px"></td>
    <td><button type="button" class="small ghost danger">${t("Remove")}</button></td>`;
  $("button", tr).addEventListener("click", () => tr.remove());
  return tr;
}

const BUSY_TYPES = { jellyfin: "Jellyfin (playback, tasks)", command: "Command over SSH (exit 0 = busy)", homeassistant: "Home Assistant entity",
  sonarr: "Sonarr (queue)", radarr: "Radarr (queue)", sabnzbd: "SABnzbd (downloads, post-processing)" };
function busyRow(c) {
  const tr = document.createElement("tr");
  const render = () => {
    const type = $("[data-b=type]", tr).value;
    const cell = $(".busy-fields", tr);
    const v = (f) => esc(c[f] ?? "");
    cell.innerHTML = type === "sonarr" || type === "radarr" || type === "sabnzbd"
      ? `<div class="grid2"><input data-b="url" placeholder="http://192.168.7.10:${{ sonarr: 8989, radarr: 7878, sabnzbd: 8080 }[type]}" value="${v("url")}"><input data-b="api_key" type="password" autocomplete="off" placeholder="${esc(t("API key"))}" value="${v("api_key")}"></div>`
        + (type === "sabnzbd" ? `<label class="check"><input type="checkbox" data-b="queued" ${c.queued === false ? "" : "checked"}> ${t("Count downloads waiting for post-processing")}</label>` : "")
      : type === "jellyfin"
      ? `<div class="grid2"><input data-b="url" placeholder="http://192.168.7.10:8096" value="${v("url")}"><input data-b="api_key" type="password" autocomplete="off" placeholder="${esc(t("API key"))}" value="${v("api_key")}"></div>
         <label class="check"><input type="checkbox" data-b="include_paused" ${c.include_paused === false ? "" : "checked"}> ${t("Count paused playback")}</label>`
      : type === "command"
        ? `<input data-b="command" placeholder="pgrep -x rsync || pgrep -x borg" value="${v("command")}">`
        : `<div class="grid2"><input data-b="entity_id" placeholder="binary_sensor.nas_backup" value="${v("entity_id")}"><input data-b="state" placeholder="${esc(t("busy when state is"))}: on" value="${esc(c.state ?? "on")}"></div>`;
  };
  tr.innerHTML = `<td><select data-b="type">${Object.entries(BUSY_TYPES).map(([k, l]) => `<option value="${k}" ${c.type === k ? "selected" : ""}>${esc(t(l))}</option>`).join("")}</select></td>
    <td class="busy-fields"></td><td><button type="button" class="small ghost danger">${t("Remove")}</button></td>`;
  $("[data-b=type]", tr).addEventListener("change", () => { c = { type: $("[data-b=type]", tr).value }; render(); });
  $("button", tr).addEventListener("click", () => tr.remove());
  render();
  return tr;
}

function collectBusy(node) {
  return $$(".busy-table tbody tr", node).map((tr) => {
    const g = (f) => { const el = $(`[data-b="${f}"]`, tr); return el ? (el.type === "checkbox" ? el.checked : el.value.trim()) : undefined; };
    const type = g("type");
    if (type === "jellyfin") return g("url") ? { type, url: g("url"), api_key: g("api_key"), include_paused: g("include_paused") } : null;
    if (type === "command") return g("command") ? { type, command: g("command") } : null;
    if (type === "sonarr" || type === "radarr") return g("url") ? { type, url: g("url"), api_key: g("api_key") } : null;
    if (type === "sabnzbd") return g("url") ? { type, url: g("url"), api_key: g("api_key"), queued: g("queued") } : null;
    return g("entity_id") ? { type, entity_id: g("entity_id"), state: g("state") || "on" } : null;
  }).filter(Boolean);
}

const SLEEP_FIELDS = ["method", "user", "port", "key", "command", "url", "token", "service", "entity_id"];
const SLEEP_BY_METHOD = { ssh: ["user", "port", "key", "command"], webhook: ["url", "token"], homeassistant: ["service", "entity_id"] };
const splitLines = (v) => v.split("\n").map((x) => x.trim()).filter(Boolean);

function serverOptions(node, s) {
  const val = (f) => $(`[data-f="${f}"]`, node).value.trim();
  s.quiet_hours = splitLines($('[data-f="quiet_hours"]', node).value);
  const list = (v) => v.split(/[,\n]+/).map((x) => x.trim()).filter(Boolean);
  s.quiet_hours_except = { proxies: list(val("quiet_hours_except.proxies")), clients: list(val("quiet_hours_except.clients")) };
  s.wake_schedule = splitLines($('[data-f="wake_schedule"]', node).value);
  s.depends_on = val("depends_on").split(/[\s,]+/).map((x) => x.toLowerCase()).filter(Boolean);
  if (val("awake_warning_hours")) s.awake_warning_hours = Number(val("awake_warning_hours"));
  if (val("auto_sleep.idle_minutes")) s.auto_sleep = { idle_minutes: Number(val("auto_sleep.idle_minutes")) };
  s.wake_method = val("wake_method") || "wol";
  if (s.wake_method !== "wol") s.ha_wake = { service: val("ha_wake.service"), entity_id: val("ha_wake.entity_id") };
  if (val("power_sensor")) s.power_sensor = val("power_sensor");
  if (val("awake_above_watts")) s.awake_above_watts = Number(val("awake_above_watts"));
  if (val("wake_relay.url")) s.wake_relay = { url: val("wake_relay.url"), token: val("wake_relay.token") };
  if (val("calendar.entity_id")) {
    s.calendar = { entity_id: val("calendar.entity_id"), match: val("calendar.match") };
    if (val("calendar.before_minutes") !== "") s.calendar.before_minutes = Number(val("calendar.before_minutes"));
  }
  s.backup_windows = splitLines($('[data-f="backup_windows"]', node).value);
  if (val("power_cycle.entity_id")) {
    s.power_cycle = { entity_id: val("power_cycle.entity_id") };
    if (val("power_cycle.off_seconds")) s.power_cycle.off_seconds = Number(val("power_cycle.off_seconds"));
    if (val("power_cycle.max_per_day")) s.power_cycle.max_per_day = Number(val("power_cycle.max_per_day"));
  }
  s.busy_checks = collectBusy(node);
  if ($('[data-f="smart.enabled"]', node).checked) {
    s.smart = { enabled: true, devices: val("smart.devices").split(/[\s,]+/).filter(Boolean), sudo: $('[data-f="smart.sudo"]', node).checked };
    if (val("smart.min_hours") !== "") s.smart.min_hours = Number(val("smart.min_hours"));
  }
  if ($('[data-f="predict.enabled"]', node).checked) {
    s.predict = { enabled: true, prewake: $('[data-f="predict.prewake"]', node).checked };
    if (val("predict.lead_minutes") !== "") s.predict.lead_minutes = Number(val("predict.lead_minutes"));
    if (val("predict.early_sleep_minutes") !== "") s.predict.early_sleep_minutes = Number(val("predict.early_sleep_minutes"));
    if (val("predict.min_share") !== "") s.predict.min_share = Number(val("predict.min_share")) / 100;
    if (val("predict.weeks") !== "") s.predict.weeks = Number(val("predict.weeks"));
  }
  const method = val("sleep.method");
  if (method) {
    s.sleep = { method };
    SLEEP_BY_METHOD[method].forEach((f) => {
      const v = val("sleep." + f);
      if (v !== "") s.sleep[f] = f === "port" ? Number(v) : v;
    });
  }
  return s;
}

function collectConfig() {
  const servers = {};
  $$(".server-form").forEach((node) => {
    const val = (f) => $(`[data-f="${f}"]`, node).value.trim();
    const key = val("key").toLowerCase();
    if (servers[key]) throw new Error(t("Server key \"{key}\" is used twice", { key }));
    const s = serverOptions(node, { name: val("name") || key, mac: val("mac"), ip: val("ip") });
    SERVER_FIELDS.forEach((f) => {
      const v = val(f);
      if (v !== "") s[f] = NUMERIC.has(f) ? Number(v) : v;
    });
    s.services = {};
    $$(".services-table tbody tr", node).forEach((tr) => {
      const g = (f) => $(`[data-s="${f}"]`, tr).value.trim();
      const k = g("key").toLowerCase();
      if (!k) return;
      s.services[k] = { name: g("name") || k, port: Number(g("port")), hosts: g("hosts").split(/[\s,]+/).filter(Boolean),
        health_path: g("health_path") };
    });
    servers[key] = s;
  });
  const lines = (id) => $(id).value.split("\n").map((x) => x.trim()).filter(Boolean);
  const proxies = {};
  lines("#proxies").forEach((l) => {
    const i = l.indexOf("=");
    if (i > 0) proxies[l.slice(0, i).trim()] = l.slice(i + 1).trim();
  });
  return {
    servers,
    forward_auth: { ignore_wake_paths: lines("#ignorePaths"), ignore_wake_user_agents: lines("#ignoreUAs"), waiting_page: $("#waitingPage").checked,
      wake_limit_per_day: Number($("#wakeLimit").value || 0),
      quiet_hours_except: { proxies: $("#qeProxies").value.split(/[,\n]+/).map((x) => x.trim()).filter(Boolean),
        clients: $("#qeClients").value.split(/[,\n]+/).map((x) => x.trim()).filter(Boolean) } },
    proxies,
    notifications: collectNotifications(),
    ...collectGlobal(),
  };
}
function collectExtras(cfg) {
  Object.assign(cfg.forward_auth, { waiting_page_title: $("#waitTitle").value.trim(), waiting_page_text: $("#waitText").value.trim(),
    waiting_page_logo: $("#waitLogo").value.trim() });
  cfg.primary = { url: $("#primaryUrl").value.trim(), token: $("#primaryToken").value.trim(), name: $("#primaryName").value.trim() };
  const groups = {};
  $("#groupServers").value.split("\n").forEach((l) => {
    const i = l.indexOf(":");
    if (i > 0) groups[l.slice(0, i).trim()] = l.slice(i + 1).split(/[\s,]+/).map((x) => x.toLowerCase()).filter(Boolean);
  });
  cfg.dashboard = { group_servers: groups };
  cfg.update_check = $("#updateCheck").checked;
  const fw = $("#falseWakeRequests").value.trim();
  cfg.forward_auth.false_wake_requests = fw === "" ? 3 : Number(fw);
  cfg.jobs_yaml = $("#jobsYaml").value;
  const n2 = (id, d) => ($(id).value.trim() === "" ? d : Number($(id).value));
  cfg.forward_auth.quarantine = { after: n2("#qAfter", 0), days: n2("#qDays", 7), hours: n2("#qHours", 24) };
  const names = {};
  $("#clientNames").value.split("\n").forEach((l) => {
    const i = l.indexOf("=");
    if (i > 0) names[l.slice(0, i).trim()] = l.slice(i + 1).trim();
  });
  cfg.forward_auth.client_names = names;
  cfg.notifications.actions = { url: $("#actUrl").value.trim(), token: $("#actToken").value.trim() };
  const words = (id) => $(id).value.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean);
  cfg.family_page = { enabled: $("#famEnabled").checked, title: $("#famTitle").value.trim(), servers: words("#famServers").map((x) => x.toLowerCase()),
    networks: words("#famNetworks"), trusted_proxies: words("#famProxies"), allow_wake: $("#famAllowWake").checked };
  cfg.dns_prewake = { type: $("#dnsType").value, url: $("#dnsUrl").value.trim(), username: $("#dnsUser").value.trim(), password: $("#dnsPass").value,
    clients: words("#dnsClients"), ignore_clients: words("#dnsIgnore"), interval_seconds: Number($("#dnsInterval").value) || 5 };
  cfg.config_backup = { repo: $("#bkRepo").value.trim(), token: $("#bkToken").value.trim(), branch: $("#bkBranch").value.trim() || "main",
    path: $("#bkPath").value.trim() || "config.yaml", secrets: $("#bkSecrets").checked };
  return cfg;
}

function serverFromForm(node) {
  const val = (f) => $(`[data-f="${f}"]`, node).value.trim();
  const s = { name: val("name"), mac: val("mac"), ip: val("ip"), services: {} };
  SERVER_FIELDS.forEach((f) => { const v = val(f); if (v !== "") s[f] = NUMERIC.has(f) ? Number(v) : v; });
  $$(".services-table tbody tr", node).forEach((tr) => {
    const g = (f) => $(`[data-s="${f}"]`, tr).value.trim();
    if (g("key") && g("port")) s.services[g("key").toLowerCase()] = { name: g("name"), port: Number(g("port")), health_path: g("health_path") };
  });
  return s;
}

async function testServer(node, btn) {
  const out = $(".test-result", node);
  btn.disabled = true; out.textContent = t("Testing…");
  try {
    const d = await api("test/server", { method: "POST", body: { server: serverFromForm(node) } });
    const parts = [d.packet === "sent" ? `<span class="ok-text">${t("Magic packet sent.")}</span>` : `<span class="error">${esc(t("Packet error: {e}", { e: d.packet }))}</span>`];
    parts.push(d.services.length
      ? d.services.map((v) => `${esc(v.key)}:${v.port} ${v.reachable ? `<span class="badge up">${t("up")}</span>` : `<span class="badge down">${t("down")}</span>`}`).join(" &nbsp; ")
      : t("No services to check."));
    out.innerHTML = parts.join("<br>");
  } catch (err) { out.innerHTML = `<span class="error">${esc(err.message)}</span>`; }
  btn.disabled = false;
}

$("#addTarget").addEventListener("click", () => $("#targets").appendChild(targetRow({ type: "ntfy" })));
$("#testNotify").addEventListener("click", async (e) => {
  const out = $("#notifyResult");
  e.target.disabled = true; out.textContent = t("Sending…");
  try {
    const d = await api("test/notify", { method: "POST", body: { notifications: collectNotifications() } });
    out.innerHTML = `<span class="ok-text">${t("Test notification sent")}</span>`;
    void d;
  } catch (err) {
    out.innerHTML = `<span class="error">${esc(err.message)}</span>`;
  }
  e.target.disabled = false;
});

async function testSleep(node, btn) {
  const out = $(".sleep-result", node);
  const val = (f) => $(`[data-f="${f}"]`, node).value.trim();
  const full = serverOptions(node, {});
  btn.disabled = true; out.textContent = t("Testing…");
  try {
    const d = await api("test/sleep", { method: "POST", body: { key: val("key"), server: { name: val("name"), mac: val("mac"), ip: val("ip"), sleep: full.sleep } } });
    out.innerHTML = `<span class="ok-text">✓ ${esc(d.message)}</span>`;
  } catch (err) { out.innerHTML = `<span class="error">${esc(err.message)}</span>`; }
  btn.disabled = false;
}

async function testConnection(btn, out, path) {
  btn.disabled = true; out.textContent = t("Testing…");
  try {
    const d = await api(path, { method: "POST", body: collectGlobal() });
    out.innerHTML = `<span class="ok-text">${esc(t(d.message || "Connected"))}</span>`;
  } catch (err) { out.innerHTML = `<span class="error">${esc(err.message)}</span>`; }
  btn.disabled = false;
}
$("#testHa").addEventListener("click", (e) => testConnection(e.target, $("#haResult"), "test/homeassistant"));
$("#testMqtt").addEventListener("click", (e) => testConnection(e.target, $("#mqttResult"), "test/mqtt"));

// YAML view
let settingsMode = "form";

// Unsaved changes: the form is compared with its state right after loading, so undoing an
// edit by hand also clears the bar.
let formBase = null, yamlBase = null;
const snapshot = () => JSON.parse(JSON.stringify(collectExtras(collectConfig())));
function countChanges(a, b) {
  if (JSON.stringify(a) === JSON.stringify(b)) return 0;
  const plain = (x) => x && typeof x === "object" && !Array.isArray(x);
  if (!plain(a) || !plain(b)) return 1;
  return [...new Set([...Object.keys(a), ...Object.keys(b)])].reduce((n, k) => n + countChanges(a[k], b[k]), 0);
}
const fieldValue = (el) => (el.type === "checkbox" ? String(el.checked) : el.value);
function setFormBase() {
  try { formBase = snapshot(); } catch (_) { formBase = null; }
  $$("#settingsForm input, #settingsForm select, #settingsForm textarea").forEach((el) => { el.dataset.base = fieldValue(el); });
  markChanges();
}
function changeCount() {
  if (!formBase) return 0;
  try { return countChanges(formBase, snapshot()); } catch (_) { return 1; }   // e.g. the same server key twice
}
function markChanges() {
  const n = changeCount();
  $("#changeCount").textContent = n === 1 ? t("1 change") : t("{n} changes", { n });
  $("#saveBar").classList.toggle("hidden", !n);
  $$("#settingsForm label").forEach((lb) => {
    const el = $("input, select, textarea", lb);
    const changed = !!el && el.dataset.base !== undefined && el.dataset.base !== fieldValue(el);
    lb.classList.toggle("changed", changed);
    const show = changed && el.type !== "password" && el.type !== "checkbox" && el.tagName !== "TEXTAREA";
    if (show) lb.dataset.was = t("was {v}", { v: (el.tagName === "SELECT" ? ([...el.options].find((o) => o.value === el.dataset.base) || {}).text : el.dataset.base) || t("empty") });
    else delete lb.dataset.was;
  });
  markNav();
}
function markYaml() {
  $("#yamlBar").classList.toggle("hidden", !yamlDirty());
  markNav();
}
const yamlDirty = () => yamlBase !== null && $("#yamlText").value !== yamlBase;
function unsaved() {
  if (currentTab !== "settings") return false;
  return settingsMode === "yaml" ? yamlDirty() : settingsMode === "form" && changeCount() > 0;
}
const markNav = () => $('nav [data-tab="settings"]').classList.toggle("unsaved", unsaved());
const mayLeave = () => !unsaved() || confirm(t("Discard unsaved changes?"));
["input", "change"].forEach((ev) => $("#settingsForm").addEventListener(ev, () => markChanges()));
// Buttons that add or remove rows change the form without an input event.
$("#settingsForm").addEventListener("click", (e) => { if (e.target.closest("button")) setTimeout(markChanges); });
$("#yamlText").addEventListener("input", markYaml);
window.addEventListener("beforeunload", (e) => { if (unsaved()) e.preventDefault(); });

function setSettingsMode(mode) {
  if (!["form", "yaml", "diagnose"].includes(mode)) mode = "form";
  settingsMode = mode;
  $$("[data-mode]").forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
  $("#settingsForm").classList.toggle("hidden", mode !== "form");
  $("#yamlView").classList.toggle("hidden", mode !== "yaml");
  $("#diagView").classList.toggle("hidden", mode !== "diagnose");
  $("#extraCards").classList.toggle("hidden", mode !== "form");
  formBase = yamlBase = null;
  markChanges(); markYaml();
  if (mode === "yaml") loadYaml(); else if (mode === "diagnose") runDiagnose(); else loadSettings();
}
$$("[data-mode]").forEach((b) => b.addEventListener("click", () => { if (mayLeave()) setSettingsMode(b.dataset.mode); }));

async function runDiagnose() {
  const out = $("#diagResult");
  out.innerHTML = `<p class="muted">${t("Checking…")}</p>`;
  let d;
  try { d = await api("diagnose"); } catch (err) { out.innerHTML = `<p class="error">${esc(err.message)}</p>`; return; }
  const sym = { ok: "✓", warn: "!", error: "✕" };
  let area = null, html = "";
  d.checks.forEach((c) => {
    if (c.area !== area) { area = c.area; html += `<div class="area">${esc(area === "app" ? "wake-on-demand" : area)}</div>`; }
    html += `<span class="st ${c.status}" title="${esc(t(c.status))}">${sym[c.status] || "?"}</span><span>${esc(t(c.name))}</span><span class="d">${esc(c.detail)}</span>`;
  });
  const summary = { ok: t("Everything looks fine."), warn: t("Works, with warnings."), error: t("Something needs fixing.") }[d.status];
  out.innerHTML = `<div class="notice ${d.status === "ok" ? "ok" : "warn"}">${esc(summary)}</div><div class="diag">${html}</div>`;
}
$("#runDiag").addEventListener("click", runDiagnose);

async function loadVersions() {
  let d;
  try { d = await api("config/versions"); } catch (_) { return; }
  const tbl = $("#versions");
  $("#versionDiff").classList.add("hidden");
  if (!d.versions.length) { tbl.innerHTML = `<tbody><tr><td class="muted">${t("No earlier versions yet – they appear after the first save from the dashboard.")}</td></tr></tbody>`; return; }
  const label = (src) => (src.startsWith("restored version") ? src.replace("restored version", t("Restore") + " #") : t(src));
  tbl.innerHTML = `<thead><tr><th>#</th><th>${t("Time")}</th><th>${t("Source")}</th><th>${t("Size")}</th><th></th></tr></thead><tbody>` +
    d.versions.map((v) => `<tr><td>${v.id}</td><td>${fmtTime(v.ts)}${v.current ? ` <span class="badge up">${t("current")}</span>` : ""}</td>
      <td>${esc(label(v.source))}</td><td>${fmtBytes(v.size)}</td>
      <td><button type="button" class="small ghost" data-diff="${v.id}">${t("Compare")}</button>
      ${v.current ? "" : `<button type="button" class="small ghost" data-restore="${v.id}">${t("Restore")}</button>`}</td></tr>`).join("") + "</tbody>";
  $$("[data-diff]", tbl).forEach((b) => b.addEventListener("click", async () => {
    const r = await api("config/versions/" + b.dataset.diff);
    const pre = $("#versionDiff");
    pre.innerHTML = r.diff ? r.diff.split("\n").map((l) => `<span class="${l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : l.startsWith("@@") ? "hunk" : ""}">${esc(l)}</span>`).join("\n") : esc(t("No differences."));
    pre.classList.remove("hidden");
  }));
  $$("[data-restore]", tbl).forEach((b) => b.addEventListener("click", async () => {
    if (!confirm(t("Restore this version? The current file is kept as a version too."))) return;
    try { await api(`config/versions/${b.dataset.restore}/restore`, { method: "POST" }); toast(t("Restored and applied")); servicesForFilter = []; loadYaml(); }
    catch (err) { toast(err.message); }
  }));
}

async function loadYaml() {
  loadVersions();
  $("#yamlError").textContent = "";
  try {
    const d = await api("config/raw");
    $("#yamlText").value = d.yaml;
    yamlBase = $("#yamlText").value;
    markYaml();
    $("#saveYaml").disabled = !d.writable;
  } catch (err) { $("#yamlError").textContent = err.message; }
}
$("#reloadYaml").addEventListener("click", loadYaml);
$("#saveYaml").addEventListener("click", async () => {
  $("#yamlError").textContent = "";
  try {
    await api("config/raw", { method: "PUT", body: { yaml: $("#yamlText").value } });
    toast(t("Saved and applied – no restart needed"));
    servicesForFilter = [];
    loadYaml();
  } catch (err) { $("#yamlError").textContent = err.message; }
});
$("#exportYaml").addEventListener("click", () => {
  const blob = new Blob([$("#yamlText").value], { type: "text/yaml" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `wake-on-demand-config-${new Date().toISOString().slice(0, 10)}.yaml`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
});
$("#importYaml").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  $("#yamlText").value = await file.text();
  markYaml();
  e.target.value = "";
  toast(t("Imported – check and save"));
});

$("#addServer").addEventListener("click", () => {
  const n = $$(".server-form").length + 1;
  const node = serverForm("server" + n, { name: "", services: {} });
  $("#serverForms").appendChild(node);
  $(".services-table tbody", node).appendChild(serviceRow("", { hosts: [] }));
  node.scrollIntoView({ behavior: "smooth" });
});
$("#reloadConfig").addEventListener("click", loadSettings);

$("#settingsForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#saveError").textContent = "";
  let cfg;
  try { cfg = collectExtras(collectConfig()); } catch (err) { $("#saveError").textContent = err.message; return; }
  $("#saveBtn").disabled = true;
  try {
    const d = await api("config", { method: "PUT", body: cfg });
    renderConfig(d.config);
    setFormBase();
    servicesForFilter = [];
    toast(t("Saved and applied – no restart needed"));
  } catch (err) { $("#saveError").textContent = err.message; }
  $("#saveBtn").disabled = false;
});

// ---------------------------------------------------------------- start ----
applyTheme();
applyPrefs();
(async () => {
  try {
    const d = await api("session");
    if (!d.enabled) throw new Error("Dashboard disabled");
    sessionInfo = d;
    document.body.classList.toggle("role-user", d.role === "user");
    $("#ssoUser").textContent = d.user || "";
    $("#logout").classList.toggle("hidden", !!d.sso && !d.logout_url);
    $("#ssoRetry").classList.toggle("hidden", d.password);
    $("#password").classList.toggle("hidden", !d.password);
    $("#loginForm button[type=submit]").classList.toggle("hidden", !d.password);
    $("#passkeyLogin").classList.toggle("hidden", !d.passkeys);
    d.authenticated ? showMain() : showLogin(d.password ? undefined : t("Password login is off – sign in through your SSO portal."));
  } catch (err) {
    const disabled = /disabled/i.test(err.message);
    showLogin(disabled ? t("The dashboard is disabled. Set DASHBOARD_PASSWORD to enable it.") : err.message);
    $("#loginForm button").disabled = disabled;
  }
})();

// Installable app: the service worker only caches the page shell, never API data.
if ("serviceWorker" in navigator && window.isSecureContext) {
  navigator.serviceWorker.register("sw.js").catch(() => { /* not critical */ });
}
