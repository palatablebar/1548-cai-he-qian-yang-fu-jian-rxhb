import json
from pathlib import Path

import pytest
from proofswatch.entry import app
from proofswatch.pipeline import execute, open_fixture, preview

ROUTE = '/api/proofswatch'
PAPER_FIXTURE = Path(__file__).resolve().parents[1] / 'sample_data' / 'paper_change_sample.json'


def test_preset_workbench_has_real_business_rows():
    output = app.test_client().get(ROUTE+'/overview').get_json()
    assert len(output['metrics']) == 5 and len(output['sections']) == 8
    assert len(output['rows']) >= 10
    assert output['model'] == '高斯朴素贝叶斯签样'


def test_scenario_reallocates_business_capacity():
    test_client = app.test_client()
    tight = test_client.post(ROUTE+'/run',json={'capacity':1}).get_json()
    wide = test_client.post(ROUTE+'/run',json={'capacity':60,'strategy':'focus'}).get_json()
    assert tight['feature_stamp'] == wide['feature_stamp']
    assert tight['rows'] != wide['rows']
    assert tight['run_id'] != wide['run_id']


def test_windows_refuse_bad_document():
    response = app.test_client().post(ROUTE+'/run',json={'records':[{}]})
    assert response.status_code == 422 and response.get_json()['code'] == 'INVALID_BATCH'


def test_exact_health_and_template_match():
    test_client = app.test_client()
    assert test_client.get('/health').get_json() == {'status':'ok','service':'proofswatch'}
    assert '彩盒签样复检' in test_client.get('/').get_data(as_text=True)
    assert test_client.get('/static/desk.js').status_code == 200


def test_entered_data_matches_preset_when_identical():
    result = app.test_client().post(ROUTE+'/run',json=open_fixture())
    assert result.status_code == 200
    assert result.get_json()['run_id'] == preview()['run_id']


def test_input_order_cannot_change_disposition():
    dataset = open_fixture()
    forward = execute(dataset['records'])
    backward = execute(list(reversed(dataset['records'])))
    assert forward['run_id'] == backward['run_id']
    assert forward['rows'] == backward['rows']


def test_changed_profile_fetches_matching_stage():
    web = app.test_client()
    run = web.post(ROUTE+'/run',json={'capacity':6, 'strategy':'focus'}).get_json()
    found = web.get(ROUTE+'/stages/'+run['sections'][6]['key']+'?capacity=6&strategy=focus')
    assert found.status_code == 200
    assert found.get_json() == {**run['sections'][6],'run_id':run['run_id']}


@pytest.mark.parametrize('capacity',[0,True,61,None,'8',3.5])
def test_capacity_type_check(capacity):
    response = app.test_client().post(ROUTE+'/run',json={'capacity':capacity})
    assert response.status_code == 422


def test_paper_release_stage_is_queryable():
    document = json.loads(PAPER_FIXTURE.read_text(encoding='utf-8'))
    response = app.test_client().post(ROUTE+'/run', json={
        'records': document['records'], 'as_of': document['as_of'],
        'rescans': document['rescans']})
    assert response.status_code == 200
    payload = response.get_json()
    assert payload['sections'][8]['key'] == 'paper_release'
    assert payload['paper_release']['paper_seats'] == 0
    verdict = {row['单号']: row for row in payload['paper_release']['verdicts']}
    assert verdict['PB-2101']['放行结论'] == '放行'
    stage = app.test_client().get(ROUTE+'/stages/paper_release')
    assert stage.status_code == 200


def test_missing_paper_batch_turns_manual_without_seat():
    document = json.loads(PAPER_FIXTURE.read_text(encoding='utf-8'))
    payload = app.test_client().post(ROUTE+'/run', json={
        'records': document['records'], 'as_of': document['as_of']}).get_json()
    manual = payload['sections'][8]['errors']
    assert any(row['原因'] == 'PAPER_BATCH_REQUIRED' for row in manual)
    paper_ledger = payload['paper_release']['ledger']
    assert all(line['占用工位'] == 0 for line in paper_ledger)
    assert payload['paper_release']['paper_seats'] == 0


def test_invalid_rescan_payload_is_rejected():
    response = app.test_client().post(ROUTE+'/run', json={'rescans': []})
    assert response.status_code == 422
