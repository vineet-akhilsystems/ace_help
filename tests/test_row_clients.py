from backend.app_models import Ticket
from backend.services.planner import PlannedItem
from backend.services import row_clients as rc

LISTS = {'client': ['Augastam (New Product) ', 'Ovum-Augastam', 'Care Aurangabad', 'Patient Portal', 'Aster Oman',
                    'Aster Mother'],
         'module': ['Augastam ai', 'Laboratory', 'EMR']}
TICKETS = [Ticket(ticket='ASPL-100001', description='chatbot', client='Augastam (New Product)', module='Augastam ai'),
           Ticket(ticket='ASPL-100002', description='prompts', client='Augastam (New Product)', module='Augastam ai'),
           Ticket(ticket='ASPL-100003', description='lab report', client='Care Aurangabad', module='Laboratory'),
           Ticket(ticket='ASPL-100004', description='old', module='EMR')]  # no client: an older cached list


def rows(*items):
    return [PlannedItem(**item) for item in items]


def test_ace_name_snaps_to_aces_spelling_or_refuses():
    assert rc.ace_name('care  AURANGABAD', LISTS['client']) == 'Care Aurangabad'
    assert rc.ace_name('Augastam', LISTS['client']) == 'Augastam (New Product)'  # its name before the brackets
    assert rc.ace_name('Aster', LISTS['client']) is None  # two Aster clients: unsure
    assert rc.ace_name('Nobody Ltd', LISTS['client']) is None
    assert rc.ace_name('Aurang', LISTS['client']) is None  # part of a word: no guess
    assert rc.ace_name('Aurangabad', LISTS['client']) == 'Care Aurangabad'
    assert rc.ace_name('Nobody Ltd', []) == 'Nobody Ltd'  # lists not read from ACE yet


def test_client_comes_from_ticket_then_agent_then_text_then_usual():
    items = rows({'description': 'Guided the lab report work.', 'ticket': 'ASPL-100003', 'client': 'Aster Oman'},
                 {'description': 'Checked the report.', 'client': 'aster oman', 'module': 'emr'},
                 {'description': 'Fixed the lab layout for care aurangabad.'},
                 {'description': 'Worked on the Patient Portal login.'},
                 {'description': 'Worked on Augastam prompts.'})
    warnings = []
    rc.assign_clients(items, TICKETS, warnings, LISTS)
    assert [(i.client, i.module) for i in items] == [
        ('Care Aurangabad', 'Laboratory'), ('Aster Oman', 'EMR'), ('Care Aurangabad', 'Laboratory'),
        # "Patient Portal" is an ACE client, but not one of the person's: no guess from a common phrase
        ('Augastam (New Product)', 'Augastam ai'), ('Augastam (New Product)', 'Augastam ai')]
    assert warnings == []


def test_unknown_names_from_the_agent_fall_back_with_a_warning():
    items = rows({'description': 'Fixed the lab layout for Care Aurangabad.', 'client': 'Care Hospital',
                  'module': 'Payroll'})
    warnings = []
    rc.assign_clients(items, TICKETS, warnings, LISTS)
    assert (items[0].client, items[0].module) == ('Care Aurangabad', 'Laboratory')
    assert warnings == ['"Care Hospital" is not a client in ACE, so that row uses Care Aurangabad. Check the row\'s '
                        'client.', '"Payroll" is not a module in ACE. Check the row\'s module.']


def test_with_no_tickets_the_older_setting_or_default_is_used(monkeypatch):
    monkeypatch.setenv('ACE_TS_CLIENT', 'Akhil HR')
    monkeypatch.setenv('ACE_TS_MODULE', 'Recruitment')
    items = rows({'description': 'Interviewed two candidates.'})
    rc.assign_clients(items, [], [], {})
    assert (items[0].client, items[0].module) == ('Akhil HR', 'Recruitment')


def test_the_client_named_first_wins():
    assert rc.named_client('For Ovum-Augastam, then Care Aurangabad.', TICKETS + [
        Ticket(ticket='ASPL-100005', description='x', client='Ovum-Augastam', module='EMR')]) == 'Ovum-Augastam'
    assert rc.named_client('Nothing named here.', TICKETS) is None


def test_client_brief_lists_the_persons_clients_most_used_first():
    assert rc.client_brief(TICKETS) == [{'client': 'Augastam (New Product)', 'modules': ['Augastam ai']},
                                        {'client': 'Care Aurangabad', 'modules': ['Laboratory']}]
    assert rc.usual(TICKETS) == ('Augastam (New Product)', 'Augastam ai')


def test_a_ticket_without_a_module_takes_the_module_used_with_its_client():
    tickets = TICKETS + [Ticket(ticket='ASPL-100006', description='x', client='Care Aurangabad')]
    items = rows({'description': 'Lab work.', 'ticket': 'ASPL-100006'})
    rc.assign_clients(items, tickets, [], LISTS)
    assert (items[0].client, items[0].module) == ('Care Aurangabad', 'Laboratory')
