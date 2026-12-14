

def test_the_admin_settings_route_still_accepts_the_deployment_following_keys():
    import inspect
    from routes import auth_routes
    from src import settings as st
    assert "game_one_check_no_stitch" in st.DEPLOYMENT_FOLLOWING_KEYS and "game_shadow_extractors" in st.DEPLOYMENT_FOLLOWING_KEYS
    assert "DEPLOYMENT_FOLLOWING_KEYS" in inspect.getsource(auth_routes)
