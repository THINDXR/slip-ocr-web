# Vercel entrypoint: runs the same Flask app as `python -m webapp`
from webapp.app import app  # noqa: F401
