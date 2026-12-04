"""Each timesheet row's ACE client and module. A person can work for several clients on one day, so every row gets
its own: from the row's ticket, else what the drafting agent named, else a client of the person's own tickets that
the description names, else the client their tickets use most."""
import re
from collections import Counter
from backend.app_models import ts_client, ts_module


def _key(text) -> str:
    return ' '.join(str(text or '').split()).casefold()


def _base(text) -> str:
    """The name without a bracketed part: "Augastam (New Product)" -> "augastam"."""
    return re.sub(r'\s*\([^)]*\)', '', _key(text)).strip(' .,-')


def ace_name(value, choices) -> str | None:
    """ACE's own spelling of a client or module name (case and spacing ignored, then the only ACE name with that
    name before its brackets, then the only one containing it as whole words); None when unsure. Kept as written
    when the lists have not been read from ACE yet."""
    value = ' '.join(str(value or '').split())
    if not value:
        return None
    if not choices:
        return value
    wanted = _key(value)
    for test in (lambda c: _key(c) == wanted, lambda c: _base(c) == wanted,
                 lambda c: len(wanted) >= 4 and re.search(r'(?<!\w)' + re.escape(wanted) + r'(?!\w)', _key(c))):
        found = {c.strip() for c in choices if test(c)}
        if len(found) == 1:
            return found.pop()
        if found:
            return None
    return None


def _known(tickets) -> list:
    return [t for t in tickets if (getattr(t, 'client', '') or '').strip()]


def module_for(client: str, tickets) -> str | None:
    """The module the person's tickets for this client use most."""
    modules = Counter(t.module.strip() for t in _known(tickets)
                      if _key(t.client) == _key(client) and (t.module or '').strip())
    return modules.most_common(1)[0][0] if modules else None


def usual(tickets) -> tuple[str, str]:
    """The client the person's tickets use most and its module; else the older setting or the developers' default."""
    clients = Counter(t.client.strip() for t in _known(tickets))
    if not clients:
        return ts_client(), ts_module()
    client = clients.most_common(1)[0][0]
    return client, module_for(client, tickets) or ts_module()


def named_client(text: str, tickets) -> str | None:
    """A client of the person's own tickets that the text names ("Care Aurangabad", or "Augastam" for
    "Augastam (New Product)"); the one named first. Only their own clients, so a common word that happens to be some
    other ACE client's name ("Patient Portal") does not pick a client."""
    found = []
    for client in {t.client.strip() for t in _known(tickets)}:
        for name in {_key(client), _base(client)}:
            if len(name) < 4:
                continue
            pattern = r'(?<!\w)' + r'\s+'.join(re.escape(word) for word in name.split()) + r'(?!\w)'
            match = re.search(pattern, text or '', re.I)
            if match:
                found.append((match.start(), -len(name), client))
    return min(found)[2] if found else None


def client_brief(tickets, limit=15) -> list[dict]:
    """The person's clients, most used first, with their modules: for the drafting agent."""
    counts = Counter(t.client.strip() for t in _known(tickets))
    return [{'client': client, 'modules': [m for m, _ in Counter(
        t.module.strip() for t in _known(tickets) if t.client.strip() == client and t.module.strip()).most_common(3)]}
            for client, _ in counts.most_common(limit)]


def assign_clients(items, tickets, warnings: list, lists: dict | None = None) -> None:
    """Sets client and module on every planned row (PlannedItem), in this order: the row's ticket (ACE's own record
    of whose work it is), the name the agent gave (checked against ACE's lists), a client of the person's tickets that
    the description names, then the client their tickets use most."""
    if lists is None:
        from backend.app_settings import ace_lists
        lists = ace_lists()
    by_ticket = {t.ticket: t for t in tickets}
    main_client, main_module = usual(tickets)
    for item in items:
        ticket = by_ticket.get(item.ticket) if item.ticket else None
        if ticket is not None and (ticket.client or '').strip():
            # The module goes with the ticket's client: its own, else the one the person uses with that client.
            module = (ticket.module or '').strip() or module_for(ticket.client, tickets) or main_module
            item.client = ace_name(ticket.client, lists.get('client')) or ticket.client.strip()
            item.module = ace_name(module, lists.get('module')) or module
            continue
        client = ace_name(item.client, lists.get('client')) if item.client else None
        if item.client and not client:
            warnings.append(f'"{item.client}" is not a client in ACE, so that row uses '
                            f'{named_client(item.description, tickets) or main_client}. Check the row\'s client.')
        client = client or named_client(item.description, tickets) or main_client
        module = ace_name(item.module, lists.get('module')) if item.module else None
        if item.module and not module:
            warnings.append(f'"{item.module}" is not a module in ACE. Check the row\'s module.')
        item.client = client
        item.module = module or module_for(client, tickets) or main_module
