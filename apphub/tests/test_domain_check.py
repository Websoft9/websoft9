from src.services import domain_check


def _resolved(a=None, aaaa=None, cname=None):
    return domain_check.Resolved(a=a or [], aaaa=aaaa or [], cname=cname or [])


def test_conflict_wins_over_resolution(monkeypatch):
    monkeypatch.setattr(domain_check, 'resolve_host', lambda domain, fresh=False: _resolved(['1.2.3.4']))
    expected = domain_check.Expected(host='create.example.com', addresses={'1.2.3.4'})

    status, _, message = domain_check.check_domain('taken.example.com', expected, {'taken.example.com': 'app-1'})

    assert status == 'conflict'
    assert 'app-1' in (message or '')


def test_matching_address_is_ok(monkeypatch):
    monkeypatch.setattr(domain_check, 'resolve_host', lambda domain, fresh=False: _resolved(['1.2.3.4']))
    expected = domain_check.Expected(host='create.example.com', addresses={'1.2.3.4'})

    status, _, _ = domain_check.check_domain('app.example.com', expected, {})

    assert status == 'ok'


def test_cname_to_platform_is_ok_even_with_other_addresses(monkeypatch):
    monkeypatch.setattr(
        domain_check,
        'resolve_host',
        lambda domain, fresh=False: _resolved(['9.9.9.9'], cname=['create.example.com']),
    )
    expected = domain_check.Expected(host='create.example.com', addresses={'1.2.3.4'})

    status, _, _ = domain_check.check_domain('app.example.com', expected, {})

    assert status == 'ok'


def test_missing_record_is_not_found(monkeypatch):
    monkeypatch.setattr(domain_check, 'resolve_host', lambda domain, fresh=False: _resolved())
    expected = domain_check.Expected(host='create.example.com', addresses={'1.2.3.4'})

    status, _, _ = domain_check.check_domain('app.example.com', expected, {})

    assert status == 'not_found'


def test_other_address_is_wrong_target(monkeypatch):
    monkeypatch.setattr(domain_check, 'resolve_host', lambda domain, fresh=False: _resolved(['9.9.9.9']))
    expected = domain_check.Expected(host='create.example.com', addresses={'1.2.3.4'})

    status, _, message = domain_check.check_domain('app.example.com', expected, {})

    assert status == 'wrong_target'
    assert '1.2.3.4' in (message or '')


def test_cdn_chain_is_proxied(monkeypatch):
    monkeypatch.setattr(
        domain_check,
        'resolve_host',
        lambda domain, fresh=False: _resolved(['104.16.0.1'], cname=['app.example.com.cdn.cloudflare.net']),
    )
    expected = domain_check.Expected(host='create.example.com', addresses={'1.2.3.4'})

    status, _, _ = domain_check.check_domain('app.example.com', expected, {})

    assert status == 'proxied'


def test_unknown_platform_address_is_skipped(monkeypatch):
    monkeypatch.setattr(domain_check, 'resolve_host', lambda domain, fresh=False: _resolved(['9.9.9.9']))
    expected = domain_check.Expected(host=None, addresses=set())

    status, _, _ = domain_check.check_domain('app.example.com', expected, {})

    assert status == 'skipped'


def test_private_suffix_is_skipped(monkeypatch):
    monkeypatch.setattr(domain_check, 'resolve_host', lambda domain, fresh=False: _resolved(['192.168.1.10']))
    expected = domain_check.Expected(host='create.example.com', addresses={'1.2.3.4'})

    status, _, _ = domain_check.check_domain('nas.internal', expected, {})

    assert status == 'skipped'


def test_private_address_is_skipped(monkeypatch):
    monkeypatch.setattr(domain_check, 'resolve_host', lambda domain, fresh=False: _resolved(['192.168.1.10']))
    expected = domain_check.Expected(host='create.example.com', addresses={'1.2.3.4'})

    status, _, _ = domain_check.check_domain('app.example.com', expected, {})

    assert status == 'skipped'


def test_check_domains_deduplicates(monkeypatch):
    monkeypatch.setattr(domain_check, 'resolve_host', lambda domain, fresh=False: _resolved(['1.2.3.4']))
    monkeypatch.setattr(domain_check, 'occupied_hosts', lambda exclude_app=None: {})

    _, results = domain_check.check_domains(
        ['App.Example.com', 'app.example.com.', ''],
        expected_host='create.example.com',
    )

    assert [item[0] for item in results] == ['app.example.com']


def test_expected_host_falls_back_to_wildcard_probe(monkeypatch):
    # Wildcard setups have no record on the apex, so the platform address comes from a probe label.
    def fake_resolve(domain, fresh=False):
        if domain.startswith('w9-probe.'):
            return _resolved(['1.2.3.4'])
        return _resolved()

    monkeypatch.setattr(domain_check, 'resolve_host', fake_resolve)

    expected = domain_check.resolve_expected('create.example.com')

    assert expected.source == 'wildcard'
    assert expected.addresses == {'1.2.3.4'}


def test_expected_host_keeps_apex_result_when_available(monkeypatch):
    def fake_resolve(domain, fresh=False):
        if domain == 'create.example.com':
            return _resolved(['5.6.7.8'])
        return _resolved(['1.2.3.4'])

    monkeypatch.setattr(domain_check, 'resolve_host', fake_resolve)

    expected = domain_check.resolve_expected('create.example.com')

    assert expected.source == 'dns'
    assert expected.addresses == {'5.6.7.8'}
