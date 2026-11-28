```
tests/
│
├── unit/
│   │
│   ├── all_years/
│   │   ├── test_one_year_run.py
│   │   ├── test_run.py
│   │   ├── test_stats.py
│   │   └── test_views.py
│   │
│   ├── database/
│   │   │
│   │   ├── analytics/
│   │   │   ├── test_client.py
│   │   │   ├── test_maps.py
│   │   │   └── test_replica_db.py
│   │   │
│   │   └── views_db/
│   │       │
│   │       └── services/
│   │           ├── test_crud_service.py
│   │           ├── test_crud_upsert.py
│   │           ├── test_database_service.py
│   │           ├── test_language_count_service.py
│   │           ├── test_statistic_service.py
│   │           ├── test_title_service.py
│   │           └── test_view_service.py
│   │
│   ├── io/
│   │   └── test_dump_utils.py
│   │
│   ├── services/
│   │   ├── __init__.py
│   │   ├── test_mdwiki_page_mwclient.py
│   │   ├── test_mw_views.py
│   │   └── test_mw_views1.py
│   │
│   ├── views_utils/
│   │   ├── __init__.py
│   │   └── test_views_fetcher.py
│   │
│   ├── wikitext/
│   │   └── test_texts_utils.py
│   │
│   ├── test_config.py
│   ├── test_report_generator.py
│   ├── test_sql_loader.py
│   ├── test_titles_loader.py
│   └── test_titles_utils.py
│
├── __init__.py
└── conftest.py

```