from contextlib import contextmanager
from pathlib import Path
import sqlite3


SCHEMA = SCHEMA_VERSION = 1
SCHEMA_PATH = Path(__file__).with_name('schema.sql')


def initialize(connection):
    connection.execute('PRAGMA journal_mode=WAL').fetchone()
    existing = connection.execute('PRAGMA user_version').fetchone()[0]
    if existing > SCHEMA_VERSION:
        raise RuntimeError(f'Unsupported catalog schema {existing}; expected {SCHEMA_VERSION}')
    if existing < SCHEMA_VERSION:
        connection.executescript(SCHEMA_PATH.read_text(encoding='utf-8'))



from contextlib import closing


class Store:
    def __init__(self, filename):
        self.file = Path(filename)
        folder = self.file.parent
        if not folder.exists():
            folder.mkdir(exist_ok=True,parents=True)
        with self.connection() as registry:
            initialize(registry)

    @contextmanager
    def connection(self):
        connection = sqlite3.connect(self.file,timeout=8.0)
        with closing(connection) as bounded:
            bounded.row_factory = sqlite3.Row
            yield bounded

    @contextmanager
    def transaction(self, *, write=False):
        with self.connection() as database:
            with closing(database.cursor()) as cursor:
                cursor.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                try:
                    yield database
                except BaseException:
                    database.rollback()
                    raise
                else:
                    database.commit()

    def healthy(self):
        with self.transaction() as handle:
            head, = handle.execute('SELECT active FROM serving_head LIMIT 1').fetchone()
            mode, = handle.execute('PRAGMA journal_mode').fetchone()
        return {'ready':True,'edition':head,'storage':mode}
