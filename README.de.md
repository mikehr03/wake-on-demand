# Wake on Demand für Home Assistant

> [!IMPORTANT]
> **Das ist nur die Integration, nicht der Dienst.** Wake on Demand selbst läuft separat per Docker
> und wird von HACS bzw. dem Marketplace nicht mitinstalliert. Ohne den laufenden Dienst hat die
> Integration nichts, womit sie sich verbinden kann.

Wake on Demand weckt einen schlafenden Server per Wake-on-LAN, sobald jemand einen seiner Dienste
öffnet. Diese Integration zeigt deine Server in Home Assistant an und macht sie steuerbar.

## Einrichtung

1. **Den Dienst per Docker starten**, im selben Netz wie der schlafende Server:
   [Installationsanleitung](docs/installation.md) (Englisch).
2. Diese Integration herunterladen und Home Assistant neu starten.
3. Einstellungen → Geräte & Dienste → **Integration hinzufügen** → Wake on Demand.
4. Die Adresse des Dienstes eintragen, `http://<host>:8080`, dazu ein Token. Das Token erstellst du im
   Dashboard des Dienstes unter Einstellungen → API-Tokens, mit den Rechten `status` und `control`.

## Was du bekommst

- Status jedes Servers: schläft, startet, wach oder beschäftigt, dazu letztes Wecken, Bootzeit und Zeit
  bis zum Schlafen
- Buttons zum Wecken, Schlafenlegen und Starten von Jobs, dazu ein Wachhalte-Timer
- Schalter für Auto-Schlaf, geplantes Wecken und Ruhezeiten
- Energie und Kosten, wenn der Dienst einen Stromsensor hat
- Eine fertige Dashboard-Karte: Dashboard bearbeiten → Karte hinzufügen → **Wake on Demand** → Speichern
- Aktionen für Automationen

Alle Entitäten und Optionen: [Doku der Integration](docs/homeassistant/integration.md) (Englisch).

![Die Karte in Dunkel und Hell, kompakt und als Verlauf](docs/screenshots/ha-card-de.png)

Der Dienst hat dazu ein eigenes Web-Dashboard:

![Dashboard des Dienstes](docs/screenshots/overview-dark-de.png)
