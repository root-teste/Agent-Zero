"""Chaves do lab: .env primeiro, cofre depois, valor nunca exposto."""
import pytest

from core.llm import cloud_model
from core.lab import lab_keys
from core.integrations import paperclip_client
from core.guard import private_connections


@pytest.fixture
def vault(monkeypatch):
    store = {}

    def load(name):
        assert name == "lab_keys"
        if name not in store:
            raise private_connections.ConnectionUnavailable("vazio")
        return dict(store[name])

    def save(name, values):
        store[name] = dict(values)
        return {"configured": True}

    monkeypatch.setattr(private_connections, "load", load)
    monkeypatch.setattr(private_connections, "save", save)
    for name in lab_keys.NAMES:
        monkeypatch.delenv(name, raising=False)
    return store


def test_sem_chave_em_lugar_nenhum(vault):
    assert lab_keys.get("PAPERCLIP_API_KEY") == ""
    assert lab_keys.source("PAPERCLIP_API_KEY") is None
    assert cloud_model.configured() is False
    with pytest.raises(paperclip_client.PaperclipUnavailable):
        paperclip_client.agents()


def test_cofre_e_env_tem_prioridade(vault, monkeypatch):
    lab_keys.save("NINEROUTER_API_KEY", "sintetica-cofre")
    assert lab_keys.source("NINEROUTER_API_KEY") == "cofre"
    assert lab_keys.get("NINEROUTER_API_KEY") == "sintetica-cofre"
    assert cloud_model.configured() is True
    monkeypatch.setenv("NINEROUTER_API_KEY", "sintetica-env")
    assert lab_keys.source("NINEROUTER_API_KEY") == "env"
    assert lab_keys.get("NINEROUTER_API_KEY") == "sintetica-env"


def test_salvar_uma_nao_apaga_a_outra_e_remover(vault):
    lab_keys.save("NINEROUTER_API_KEY", "a1")
    lab_keys.save("PAPERCLIP_API_KEY", "b2")
    assert vault["lab_keys"]["NINEROUTER_API_KEY"] == "a1"
    assert lab_keys.remove("NINEROUTER_API_KEY") is True
    assert lab_keys.remove("NINEROUTER_API_KEY") is False
    assert lab_keys.get("PAPERCLIP_API_KEY") == "b2"


@pytest.mark.parametrize("value", ["", "   ", "com espaco", "x" * 600])
def test_valor_invalido_recusado(vault, value):
    with pytest.raises(ValueError):
        lab_keys.save("PAPERCLIP_API_KEY", value)
    assert vault == {}


def test_nome_desconhecido_recusado(vault):
    with pytest.raises(ValueError):
        lab_keys.get("OUTRA_CHAVE")


def test_cofre_indisponivel_nao_quebra_leitura(monkeypatch):
    def broken(name):
        raise private_connections.ConnectionUnavailable("Cofre local indisponível.")
    monkeypatch.setattr(private_connections, "load", broken)
    monkeypatch.delenv("PAPERCLIP_API_KEY", raising=False)
    assert lab_keys.get("PAPERCLIP_API_KEY") == ""


def test_paperclip_usa_chave_do_cofre_sem_vazar(vault, monkeypatch):
    lab_keys.save("PAPERCLIP_API_KEY", "sintetica-pc")
    monkeypatch.setenv("PAPERCLIP_COMPANY_ID", "empresa-sintetica")
    seen = {}

    class Resp:
        status_code = 401

    class Sess:
        trust_env = True
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def request(self, method, url, **kw):
            seen["auth"] = kw["headers"]["Authorization"]
            return Resp()

    monkeypatch.setattr(paperclip_client.requests, "Session", Sess)
    with pytest.raises(paperclip_client.PaperclipUnavailable) as exc:
        paperclip_client.issues()
    assert seen["auth"] == "Bearer sintetica-pc"
    assert "sintetica" not in str(exc.value)


def test_paperclip_exige_id_da_empresa(vault, monkeypatch):
    lab_keys.save("PAPERCLIP_API_KEY", "sintetica-pc")
    monkeypatch.delenv("PAPERCLIP_COMPANY_ID", raising=False)
    import pytest
    from core.integrations import paperclip_client
    with pytest.raises(paperclip_client.PaperclipUnavailable, match="PAPERCLIP_COMPANY_ID"):
        paperclip_client._cfg()
