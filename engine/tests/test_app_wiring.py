from assetfinder.app import create_app


def test_app_wires_vector_store_into_pipeline(settings):
    app = create_app(settings)
    assert app.state.vectors is not None
    assert app.state.pipeline._vectors is app.state.vectors
    assert app.state.image_cache is not None
    assert app.state.model_manager is not None
    assert app.state.tasks is not None
    assert app.state.index_service is not None
    app.state.tasks.shutdown()
