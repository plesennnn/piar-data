# 1xDEP

Školní sázkačka / soutěžní aplikace pro akce (admin na telefonu + live viewer na projektor).

## Struktura

```
1xbet/
├── admin.html      # Admin panel (mobil)
├── viewer.html     # Živý přehled pro sál
├── index.html      # Vstupní stránka
├── api/
│   ├── state.php   # GET stav
│   └── save.php    # POST uložení
└── db.json         # Data (vytvořit z db.json.example)
```

## Požadavky

- PHP 8.x + PHP-FPM
- Nginx (nebo Apache) s podporou PHP
- Zapisovatelný `db.json` pro uživatele web serveru

## Nasazení

1. Zkopíruj soubory do web root (např. `/var/www/1xbet`)
2. `cp db.json.example db.json && chown www-data:www-data db.json && chmod 664 db.json`
3. Nginx: `root` na složku projektu, `fastcgi_pass` na PHP-FPM

Příklad location pro PHP:

```nginx
location ~ \.php$ {
    include fastcgi_params;
    fastcgi_pass unix:/run/php/php8.3-fpm.sock;
    fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;
}
```

## Použití

| URL | Účel |
|-----|------|
| `/` | Odkazy admin + viewer |
| `/admin.html` | Přidávání účastníků, hlasy, kolo štěstí, losování |
| `/viewer.html` | Projekce: VS, žebříček, kolo, vítěz |

**Admin:** Hlasování → zkoušky → 🎡 kolo → 🎲 → 🏆 Zveřejnit → **Nové kolo** resetuje hlasy a zkoušku v sále.
