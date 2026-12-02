from .contracts import Edition, alias_entries
from .reconcile import apply_changes, recover_rows, summarize_change
from ..primitives import Problem, decode, fingerprint, integer, stable


from dataclasses import replace


def head(connection, sequence=None):
    if sequence is None:
        sequence = connection.execute('SELECT active FROM serving_head WHERE singleton = 1').fetchone()[0]
    if not sequence:
        return Edition()
    summary = connection.execute('SELECT * FROM serving_editions WHERE sequence = ?',(sequence,)).fetchone()
    if not summary:
        raise Problem('NO_SUCH_EDITION','edition',404)
    return Edition(number=sequence,written_at=summary['written_at'],stamp=summary['stamp'],**decode(summary['payload']))


def save(connection, old, new, source, at):
    payload = new.payload()
    digest = fingerprint(payload)
    if not source.startswith('restore:') and digest == old.stamp:
        raise Problem('EMPTY_EDITION',status=409)
    next_edition = old.number+1
    register = [next_edition,old.number,digest,stable(payload),source,at]
    connection.execute('INSERT INTO serving_editions VALUES (?,?,?,?,?,?)',register)
    connection.execute('UPDATE serving_head SET active=:next WHERE singleton=1',{'next':next_edition})
    return dict(edition=next_edition,parent=old.number,stamp=digest,records=len(new.rows),impact=summarize_change(old.rows,new.rows))


def from_expected_connection(connection, expected):
    start = head(connection)
    wanted = integer(expected,'expected')
    if wanted != start.number:
        raise Problem('EDITION_ADVANCED','expected',409)
    return start


def release(connection, expected, incoming, aliases, source, at):
    start = from_expected_connection(connection,expected)
    edits = apply_changes(start,incoming)
    dictionary = alias_entries(aliases) if aliases is not None else start.aliases
    next_state = replace(start, rows=edits[0], tombstones=edits[1], scoped=edits[2], aliases=dictionary)
    response = save(connection,start,next_state,source,at)
    additions, skipped = edits[-2:]
    return dict(response,changed=additions,unchanged=skipped)


def restore(connection, expected, target, at):
    start = from_expected_connection(connection,expected)
    sequence = integer(target,'target',1)
    source = head(connection,sequence)
    if source.number >= start.number:
        raise Problem('TARGET_MUST_BE_OLDER','target',409)
    rows, withdrawals, viewers = recover_rows(start,source)
    target = replace(source,rows=rows,tombstones=withdrawals,scoped=viewers)
    restored = save(connection,start,target,f'restore:{sequence}',at)
    restored['restored_from'] = sequence
    restored['suppressed'] = sorted(source.rows.keys()-rows.keys())
    return restored


def history(connection, cap):
    return [dict(row) for row in connection.execute('''SELECT sequence,parent,stamp,source,written_at
        FROM serving_editions INNER JOIN serving_head ON serving_head.active >= serving_editions.sequence
        ORDER BY sequence DESC LIMIT ?''',(cap,))]
