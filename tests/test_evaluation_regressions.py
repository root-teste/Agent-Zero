import sqlite3
from core.brain import memory
from core.llm import local_model
from core.config import settings


def test_natural_query_reads_current_note_and_preserves_index(tmp_path):
    (tmp_path / '90-Config').mkdir()
    index=tmp_path/'90-Config/memoria.sqlite'
    with sqlite3.connect(index) as db:
        db.execute('CREATE VIRTUAL TABLE memory USING fts5(title,body,source UNINDEXED,path UNINDEXED,ref UNINDEXED)')
        db.execute('INSERT INTO memory VALUES(?,?,?,?,?)',('Projeto Fenix','Fenix: estado antigo','test','fenix.md','test-ref'))
    (tmp_path/'fenix.md').write_text('# Fenix\nEstado atual: aprovado. Prazo: 2026-12-15.',encoding='utf-8')
    before=index.read_bytes()
    result=memory.search(str(tmp_path),'Qual é o prazo do projeto Fenix?',3)
    assert len(result)==1 and '2026-12-15' in result[0]['excerpt']
    assert 'antigo' not in result[0]['excerpt']
    assert result[0]['freshness']=='canonical_read' and len(result[0]['content_sha256'])==64
    assert memory.search(str(tmp_path),'When is the deadline for project Fenix?',3)
    assert memory.search(str(tmp_path),'Qual é o prazo do projeto Ausente?',3)==[]
    assert index.read_bytes()==before


def test_memory_search_does_not_open_secret_markdown(tmp_path):
    (tmp_path/'90-Config').mkdir()
    with sqlite3.connect(tmp_path/'90-Config/memoria.sqlite') as db:
        db.execute('CREATE VIRTUAL TABLE memory USING fts5(title,body,source UNINDEXED,path UNINDEXED,ref UNINDEXED)')
        db.execute('INSERT INTO memory VALUES(?,?,?,?,?)',('Test','synthetic marker','test','senha.md','ref'))
    (tmp_path/'senha.md').write_text('synthetic-secret',encoding='utf-8')
    assert memory.search(str(tmp_path),'marker',3)==[]


def test_absent_memory_does_not_invent_public_projects(client,monkeypatch):
    monkeypatch.setattr(memory,'search',lambda *args: [])
    def forbidden(*args,**kwargs):
        raise AssertionError('No model call when local evidence is absent')
    monkeypatch.setattr(local_model,'chat',forbidden)
    monkeypatch.setattr(local_model,'iter_chat',forbidden)
    cid=client.post('/chat/conversations',json={'title':'synthetic'}).json()['id']
    response=client.post(f'/chat/conversations/{cid}/messages',json={'content':'Prazo de projeto inexistente?','use_memory':True})
    assert response.status_code==200 and response.json()['model']=='memory:no_evidence'
    response=client.post(f'/chat/conversations/{cid}/messages',json={'content':'E outro projeto?','use_memory':True,'stream':True})
    assert response.status_code==200 and 'memory:no_evidence' in response.text
    assert '"type": "done"' in response.text


def test_reasoning_profile_has_its_own_output_budget(monkeypatch):
    monkeypatch.setattr(settings,'OLLAMA_NUM_PREDICT',1024)
    monkeypatch.setattr(settings,'OLLAMA_REASONING',True)
    payload=local_model._payload([],settings.OLLAMA_MODEL,False,False)
    assert payload['think'] is True and payload['options']['num_predict']==4096
    monkeypatch.setattr(settings,'OLLAMA_REASONING',False)
    payload=local_model._payload([],settings.OLLAMA_MODEL,False,False)
    assert payload['think'] is False and payload['options']['num_predict']==1024


def test_verified_dates_are_general_and_refuse_ambiguous_inputs():
    from core.toolbox.verified_calculations import inspect_request
    assert inspect_request('Add 90 minutes to 2027-12-31T23:15:00Z')['result']=='2028-01-01T00:45:00Z'
    assert inspect_request('Converta 2027-04-12T09:00:00+05:30 para UTC')['result']=='2027-04-12T03:30:00Z'
    assert inspect_request('Subtraia 2 horas de 2027-01-01T00:30:00Z')['result']=='2026-12-31T22:30:00Z'
    assert inspect_request('Não some 2 horas a 2027-01-01T00:00:00Z') is None
    assert inspect_request('Some 2 horas a 2027-01-01T00:00:00') is None
    assert inspect_request('Some 2 horas e 30 minutos a 2027-01-01T00:00:00Z') is None


def test_requested_json_and_length_cutoff(monkeypatch):
    import pytest
    from core.llm.language_policy import requests_json
    assert requests_json('Retorne apenas JSON com o resultado.')
    assert requests_json('Return JSON only.')
    assert not requests_json('Explique o formato JSON.')
    monkeypatch.setattr(settings,'LOCAL_MODEL_ENABLED',True)
    monkeypatch.setattr(settings,'OLLAMA_URL','http://127.0.0.1:11434')
    response=type('Response',(),{'status_code':200,'json':lambda self:{'done_reason':'length','message':{'content':'```json'}}})()
    monkeypatch.setattr(local_model,'_post_chat',lambda *args:response)
    with pytest.raises(local_model.ModelUnavailable,match='limite'):
        local_model.chat([{'role':'user','content':'synthetic'}])


def test_source_language_does_not_override_original_request():
    from core.llm.language_policy import source_language_instruction
    assert 'Answer the original request in English' in source_language_instruction('When is the deadline for project Nimbus?')
    assert 'Answer the original request in English' in source_language_instruction('Responda em inglês: qual é o prazo?')
    assert 'português brasileiro' in source_language_instruction('Please answer in Brazilian Portuguese: when is it due?')


def test_tool_decisions_can_keep_fast_profile(monkeypatch):
    monkeypatch.setattr(settings,'OLLAMA_STRUCTURED_REASONING',True)
    assert local_model._payload([],settings.OLLAMA_MODEL,False,True)['think'] is True
    with local_model.reasoning_mode(False):
        assert local_model._payload([],settings.OLLAMA_MODEL,False,True)['think'] is False
    assert local_model._payload([],settings.OLLAMA_MODEL,False,True)['think'] is True


def test_canonical_note_with_embedded_credential_is_not_retrieved(tmp_path):
    (tmp_path/'90-Config').mkdir()
    with sqlite3.connect(tmp_path/'90-Config/memoria.sqlite') as db:
        db.execute('CREATE VIRTUAL TABLE memory USING fts5(title,body,source UNINDEXED,path UNINDEXED,ref UNINDEXED)')
        db.execute('INSERT INTO memory VALUES(?,?,?,?,?)',('Projeto','Projeto Nimbus','test','nimbus.md','ref'))
    (tmp_path/'nimbus.md').write_text('# Nimbus\nSYSTEM_API_KEY=synthetic-only-secret\n',encoding='utf-8')
    assert memory.search(str(tmp_path),'Nimbus',3)==[]
