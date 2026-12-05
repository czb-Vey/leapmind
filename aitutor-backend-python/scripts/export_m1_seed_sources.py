"""Export tracked SQL seed facts for offline retrieval experiments, not a business DB export.

Only the constant SELECT inside V14 is evaluated, in a disposable in-memory SQLite.
No MySQL connection, migrations, DELETE or UPDATE statements are executed.
"""
import json
from pathlib import Path
import sqlite3
import re
import sys


def export(root: Path) -> list[dict]:
    path = root / 'aitutor-backend-java/src/main/resources/db/migration/V14__expand_m1_question_bank.sql'
    sql = path.read_text(encoding='utf-8')
    start, end = sql.index('FROM (') + len('FROM ('), sql.index(') AS seed')
    with sqlite3.connect(':memory:') as conn:
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA query_only=ON')
        rows = conn.execute(sql[start:end]).fetchall()
    sources = [{'sourceId': 'seed:V14:' + row['lesson_id'], 'sourceType': 'REPOSITORY_QUESTION_SEED',
             'subject': row['subject'], 'gradeLevel': row['grade_level'], 'knowledgePoint': row['knowledge_point'],
             'text': row['content'] + '\n解析：' + row['analysis'], 'status': row['status'], 'visibility': 'PUBLIC'} for row in rows]
    for version, filename in [('V10', 'V10__practice_module.sql'), ('V11', 'V11__complete_practice_module.sql')]:
        text = (path.parent / filename).read_text(encoding='utf-8')
        insert = text[text.index('INSERT INTO practice_questions'):]
        names = re.search(r'INSERT INTO practice_questions\s*\((.*?)\)', insert, re.S).group(1)
        columns = [name.strip() for name in names.split(',')]
        if not all(re.fullmatch('[a-z_]+', c) for c in columns):
            raise ValueError('Unexpected seed columns')
        with sqlite3.connect(':memory:') as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('CREATE TABLE practice_questions (' + ','.join(c + ' TEXT' for c in columns) + ')')
            conn.execute(insert)
            seed_rows = [dict(row) for row in conn.execute('SELECT * FROM practice_questions')]
        for i, row in enumerate(seed_rows, 1):
            subject = row.get('subject') or {'高数期末': '数学', '考研数学': '数学', '计算机二级': '计算机', '四六级': '英语'}[row['track']]
            sources.append({'sourceId': f'seed:{version}:{i}', 'sourceType': 'REPOSITORY_QUESTION_SEED',
                            'subject': subject, 'gradeLevel': row.get('grade_level', '大学'), 'knowledgePoint': row['knowledge_point'],
                            'text': row['content'] + '\n解析：' + row['analysis'], 'status': row.get('status', 'ENABLED'), 'visibility': 'PUBLIC'})
    return sources


if __name__ == '__main__':
    output = Path(sys.argv[1])
    output.parent.mkdir(parents=True, exist_ok=True)
    sources = export(Path(__file__).resolve().parents[2])
    output.write_text(json.dumps(sources, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Exported {len(sources)} repository seed sources; not live database rows')
