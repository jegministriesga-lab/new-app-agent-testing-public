def test_package_imports():
    import new_app_agent
    assert new_app_agent.__name__ == "new_app_agent"
