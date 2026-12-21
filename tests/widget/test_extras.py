"""The advice an integration gives when its package cannot be imported."""

from __future__ import annotations

from maidr.widget._extras import missing_extra_error


def _absent(package: str) -> ModuleNotFoundError:
    return ModuleNotFoundError(f"No module named '{package}'", name=package)


def test_an_absent_package_names_the_extra():
    error = missing_extra_error(_absent("shiny"), "shiny", "shiny")
    assert str(error) == (
        "maidr's Shiny integration requires the `shiny` package. "
        'Install it with: pip install "maidr[shiny]"'
    )


def test_the_integration_is_called_by_its_own_name():
    error = missing_extra_error(_absent("mlflow"), "mlflow", "mlflow", name="MLflow")
    assert str(error).startswith("maidr's MLflow integration")


def test_the_gradio_extra_is_named():
    error = missing_extra_error(_absent("gradio"), "gradio", "gradio")
    assert str(error).endswith('pip install "maidr[gradio]"')


def test_a_broken_install_is_told_apart_from_an_absent_one():
    broken = ImportError("cannot import name 'x' from 'gradio.blocks'")
    error = missing_extra_error(broken, "gradio", "gradio")
    assert "is installed but its imports failed" in str(error)
