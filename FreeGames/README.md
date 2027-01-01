# Free Games

DankBar widget that lists current free-to-keep games on GOG, Epic and Steam and marks the ones you already own. Requires DMS >= 2.1.0 and `python3`.

- Offers come from the public [LootScraper](https://github.com/eikowagenknecht/lootscraper) Atom feeds and the [GamerPower](https://www.gamerpower.com) API (PC games on GOG, Epic and Steam only), downloaded at most every 30 minutes (or via the refresh button).
- Claimed state for GOG and Epic comes from [Heroic Games Launcher](https://heroicgameslauncher.com)'s library cache (`store_cache/gog_library.json`, `legendary_library.json`). The plugin reads no passwords, cookies or tokens.
- It only knows what Heroic last synced: after claiming, refresh the library in Heroic.
- Matching is by title. Where that fails, and for Steam, mark offers by hand.
- Claiming stays manual: the plugin just opens the store page.
- Neither source says where an offer is region-locked. Tick such offers off by hand to hide them from the open list (they then read as claimed).
- GamerPower does not document a time zone for end dates (read as UTC), so remaining time may be off by some hours.

Manual marks: `~/.local/share/dms-free-games/marks.json`. Feed cache: `~/.cache/dms-free-games/`.

## Tests

```bash
python3 -m unittest discover -s FreeGames/tests -v
python3 FreeGames/tests/lint_dms.py /path/to/DankMaterialShell
```
