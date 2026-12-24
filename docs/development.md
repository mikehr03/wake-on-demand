# Development

[← Documentation](README.md)

```bash
pip install -r requirements.txt pytest
pytest

# Home Assistant integration
pip install pytest-homeassistant-custom-component
pytest -c tests_ha/pytest.ini tests_ha
```

Changes per version are listed in the [changelog](../CHANGELOG.md).
