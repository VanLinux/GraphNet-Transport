import pytest

from graphnet_transport import sumo_adapter, transport


@pytest.mark.parametrize("iterations", [0, 2])
def test_headless_simulation_and_dynamic(iterations, tmp_path):
    installation = sumo_adapter.detect()
    needed = {"sumo", "netconvert", "duarouter"}
    if not needed <= set(installation.binaries) or (iterations and not installation.dua_script):
        pytest.skip("Eclipse SUMO y sus herramientas son opcionales")
    _, graph, _ = transport.classic_braess()
    result = sumo_adapter.run(installation, graph, [("O", "D", 0, 180, 600)],
                              sumo_adapter.Simulation(duration=300, interval=60, iterations=iterations),
                              tmp_path, log=lambda _: None)
    assert result["versión SUMO"]
    assert (tmp_path / "red.net.xml").is_file()
    run = result["corridas"][0]
    assert run["indicadores de corrida"]["programados"] == 30
    assert run["indicadores de corrida"]["completados"] > 0
    assert len(run["asignación dinámica"]) == iterations
    assert run["arcos por intervalo"]
    assert run["rutas"]
