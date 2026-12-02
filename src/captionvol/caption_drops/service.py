from .contracts import ImportRequest
from .manifest import review_rows
from ..primitives import Problem, decode, fingerprint, stable


class Inbox:
    def __init__(self, connection, shipment):
        self.connection = connection
        self.batch = shipment.batch
        self.lines = shipment.rows
        self.checksum = fingerprint(self.lines)

    def remembered(self):
        found = self.connection.execute('SELECT stamp,envelope FROM freight_inbox WHERE batch=:batch',{'batch':self.batch}).fetchone()
        if found and self.checksum!=found['stamp']:
            raise Problem('IMPORT_ID_CONFLICT','batch',409)
        return decode(found['envelope']) if found else None

    def deliver(self, policy, market):
        known = self.remembered()
        if known is not None:
            return self.status(known,True)
        accepted,rejected = review_rows(self.lines,policy,market)
        archive = dict(rows=accepted,quarantine=rejected)
        self.connection.execute('INSERT INTO freight_inbox VALUES (?,?,?)',(self.batch,self.checksum,stable(archive)))
        return self.status(archive,False)

    def status(self, packet, repeated):
        return {'batch':self.batch,'accepted':len(packet['rows']),'quarantine':packet['quarantine'],'replayed':repeated}


def register(connection, message, policy, market):
    return Inbox(connection,ImportRequest.read(message)).deliver(policy,market)


def get(connection, batch):
    match = connection.execute('SELECT envelope FROM freight_inbox WHERE batch=?',(batch,)).fetchone()
    if match is None:
        raise Problem('IMPORT_MISSING','batch',404)
    return decode(match[0])
