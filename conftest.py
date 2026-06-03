# Enable the `pytester` fixture for the integration tests. `pytest_plugins`
# is only honored in the top-level (rootdir) conftest, which is why this lives
# at the project root rather than under tests/.
pytest_plugins = ["pytester"]