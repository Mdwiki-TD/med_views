```
src/
│
├── app/
│   │
│   ├── all_years/
│   │   ├── __init__.py
│   │   ├── run.py
│   │   ├── stats.py
│   │   └── views.py
│   │
│   ├── database/
│   │   │
│   │   ├── analytics/
│   │   │   ├── __init__.py
│   │   │   ├── client.py
│   │   │   ├── maps.py
│   │   │   └── replica_db.py
│   │   │
│   │   ├── views_db/
│   │   │   │
│   │   │   ├── models/
│   │   │   │   ├── __init__.py
│   │   │   │   ├── base.py
│   │   │   │   ├── language_count.py
│   │   │   │   ├── statistic.py
│   │   │   │   ├── title.py
│   │   │   │   └── view.py
│   │   │   │
│   │   │   ├── services/
│   │   │   │   │
│   │   │   │   ├── crud_service/
│   │   │   │   │   ├── __init__.py
│   │   │   │   │   ├── helper.py
│   │   │   │   │   ├── service.py
│   │   │   │   │   └── upsert.py
│   │   │   │   │
│   │   │   │   ├── __init__.py
│   │   │   │   ├── database_service.py
│   │   │   │   ├── language_count_service.py
│   │   │   │   ├── statistic_service.py
│   │   │   │   ├── title_service.py
│   │   │   │   └── view_service.py
│   │   │   │
│   │   │   └── __init__.py
│   │   │
│   │   ├── __init__.py
│   │   └── exceptions.py
│   │
│   ├── io/
│   │   └── dump_utils.py
│   │
│   ├── services/
│   │   ├── __init__.py
│   │   ├── mdwiki_page_mwclient.py
│   │   └── mw_views.py
│   │
│   ├── views_utils/
│   │   ├── __init__.py
│   │   └── views_fetcher.py
│   │
│   ├── wikitext/
│   │   ├── __init__.py
│   │   └── texts_utils.py
│   │
│   ├── __init__.py
│   ├── config.py
│   ├── report_generator.py
│   ├── sql_loader.py
│   ├── titles_loader.py
│   └── titles_utils.py
│
├── __init__.py
├── after1.py
├── after2.py
├── import_json_to_db.py
├── save_reports.py
├── start_titles.py
└── start_views.py

```