"""Idempotent upgrade for existing SQLite shop databases, with a pre-upgrade backup."""
import re
import sqlite3
from datetime import datetime
from sqlalchemy import inspect, text
from models import db


def ensure_returns_and_phone_schema():
    inspector = inspect(db.engine)
    additions = []
    for table, column, definition in [
        ('sales', 'customer_phone', 'VARCHAR(30)'),
        ('sale_returns', 'calculated_subtotal', 'FLOAT'),
        ('sale_return_items', 'product_id', 'INTEGER REFERENCES products(id)'),
    ]:
        if column not in {c['name'] for c in inspector.get_columns(table)}:
            additions.append((table, column, definition))
    rebuild = []
    for table, column in [('sale_returns', 'sale_id'), ('sale_return_items', 'sale_item_id')]:
        if not next(c for c in inspector.get_columns(table) if c['name'] == column)['nullable']:
            rebuild.append((table, column))
    if not additions and not rebuild:
        return
    db.session.remove()
    if db.engine.dialect.name != 'sqlite':
        raise RuntimeError('This shop database upgrade requires SQLite.')
    raw = db.engine.raw_connection()
    connection = raw.driver_connection
    foreign_keys = connection.execute('PRAGMA foreign_keys').fetchone()[0]
    try:
        database_path = connection.execute('PRAGMA database_list').fetchone()[2]
        if database_path:
            backup_path = database_path + '.before-returns-phone-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.bak'
            with sqlite3.connect(backup_path) as backup:
                connection.backup(backup)
        connection.execute('PRAGMA foreign_keys=OFF')
        connection.execute('BEGIN IMMEDIATE')
        previous_violations = set(connection.execute('PRAGMA foreign_key_check').fetchall())
        for table, column, definition in additions:
            connection.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')
        for table, column in rebuild:
            ddl = connection.execute('SELECT sql FROM sqlite_master WHERE type="table" AND name=?', (table,)).fetchone()[0]
            objects = connection.execute('SELECT sql FROM sqlite_master WHERE tbl_name=? AND type IN ("index", "trigger") AND sql IS NOT NULL', (table,)).fetchall()
            temporary = table + '_upgrade'
            ddl = re.sub(r'(?i)(CREATE TABLE\s+)(?:"' + table + '"|' + table + r')(?=\s|\()', r'\1' + temporary, ddl, count=1)
            ddl, changed = re.subn(r'(?i)(\b' + column + r'\s+INTEGER)\s+NOT NULL', r'\1', ddl)
            if changed != 1:
                raise RuntimeError('Unexpected return table schema; upgrade rolled back.')
            connection.execute(ddl)
            connection.execute(f'INSERT INTO {temporary} SELECT * FROM {table}')
            connection.execute(f'DROP TABLE {table}')
            connection.execute(f'ALTER TABLE {temporary} RENAME TO {table}')
            for (sql,) in objects:
                connection.execute(sql)
        if set(connection.execute('PRAGMA foreign_key_check').fetchall()) - previous_violations:
            raise RuntimeError('Database relation check failed; upgrade rolled back.')
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.execute(f'PRAGMA foreign_keys={foreign_keys}')
        raw.close()
