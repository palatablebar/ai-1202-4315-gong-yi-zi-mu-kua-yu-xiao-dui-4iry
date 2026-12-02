from .caption_drops import service as intake
from .translation_versions import service as versions
from .language_bridge import service as language
from .cue_search import service as finder
from .language_clearance import service as review
from .credit_reviews import service as signals
from .revision_claim import service as results
from .domain import MARKET, FIELD_RULES
from .primitives import Principal, Problem, RequestFrame, integer, key, moment, record, vector
from .store import Store


class Desk:
    def __init__(self, db):
        self.store = Store(db)

    def stage(self, delivery):
        with self.store.transaction(write=True) as write:
            return intake.register(write,delivery,FIELD_RULES,MARKET)

    def release(self, command):
        with self.store.transaction(write=True) as write:
            staged = command.get('batch')
            if staged is None:
                if 'aliases' not in command:
                    raise Problem('RELEASE_HAS_NO_SOURCE')
                new_rows = ()
                source = 'dictionary'
            else:
                source = key(staged,'batch')
                material = intake.get(write,source)
                new_rows = material['rows']
            return versions.release(write,command.get('expected'),new_rows,command.get('aliases'),source,moment(command.get('at')))

    def restore(self, command):
        with self.store.transaction(write=True) as write:
            checkpoint = command.get('target')
            return versions.restore(write,command.get('expected'),checkpoint,moment(command.get('at')))

    def update(self, command):
        with self.store.transaction(write=True) as write:
            return signals.write(write,command,versions.head(write))

    def lookup(self, command, delegated_reader):
        with self.store.transaction(write=True) as write:
            outputs = self.respond(write,(command,),delegated_reader)
            return outputs['decisions'][0]

    def lookup_many(self, packet, delegated_reader):
        with self.store.transaction(write=True) as write:
            return self.respond(write,vector(packet.get('queries'),'queries',24),delegated_reader)

    def respond(self, connection, question_set, delegated_reader):
        snapshot = versions.head(connection)
        answers = []
        for entry in question_set:
            question = RequestFrame.read(record(entry,'query'),delegated_reader)
            if delegated_reader.name=='anonymous' and question.follows:
                raise Problem('CONVERSATION_REQUIRES_IDENTITY',status=401)
            account = f'{delegated_reader.market}:{delegated_reader.role}:{delegated_reader.name}'
            cached, checksum = results.guard(connection,account,question.request,entry)
            context = results.previous(connection,account,question.follows)
            tokens = language.prepare(question,snapshot,context)
            live = signals.snapshot(connection,snapshot,question.at)
            draw = finder.retrieve(tokens,snapshot,question,live)
            examined = review.decide(draw,live,question,tokens)
            decision = results.issue(connection,cached,account,checksum,question,tokens,draw,examined)
            answers.append(decision)
        return dict(decisions=answers,edition=snapshot.number)

    def bootstrap(self, plan):
        with self.store.transaction(write=True) as con:
            latest = versions.head(con)
            if latest.number:
                raise Problem('BOOTSTRAP_REQUIRES_EMPTY_DESK',status=409)
            accepted = intake.register(con,plan['feed'],FIELD_RULES,MARKET)
            edition = versions.release(con,0,intake.get(con,accepted['batch'])['rows'],plan['aliases'],accepted['batch'],plan['at'])
            current = versions.head(con)
            applied = [signals.write(con,event,current) for event in plan['before']]
            return {'import':accepted,'release':edition,'signals':applied}

    def inspect(self):
        with self.store.transaction() as read:
            serving = versions.head(read)
            last = versions.history(read,40)
            totals = results.reconcile(read)
            return {'edition':serving.number,'stamp':serving.stamp,'history':last,'traffic':totals,
                    'current_records':len(serving.rows),'remembered_withdrawals':len(serving.tombstones),
                    'dictionary_entries':len(serving.aliases)}

    def health(self):
        return self.store.healthy()


def principal(role, identity=None):
    return Principal(identity or 'local-console',role,MARKET)
