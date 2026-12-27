# Third-party notices

What wake-on-demand takes from other projects and under which license. Nothing here changes the license of
wake-on-demand itself: [MIT](LICENSE).

## In this repository

| Component | License | What is used |
|---|---|---|
| [Material Design Icons](https://pictogrammers.com/library/mdi/) by Pictogrammers | [Apache-2.0](licenses/Apache-2.0.txt) | The outlines of the dashboard icons in `static/index.html` and `static/app.js` |

The Home Assistant integration in `custom_components/` contains no third-party code. It uses what Home Assistant
already provides.

## In the container image

The image `ghcr.io/mikehr03/wake-on-demand` also contains the programs below. Each one keeps its own license, and
wake-on-demand stays under MIT next to them.

### Python packages

Installed from `requirements.txt` with their dependencies. The versions are those of 2026-12-26 and move with every
image build. The license text of each package is in the image under
`/usr/local/lib/python3.12/site-packages/<package>-<version>.dist-info/`.

| Package | Version | License |
|---|---|---|
| [blinker](https://github.com/pallets-eco/blinker) | 1.9.0 | MIT |
| [cbor2](https://github.com/agronholm/cbor2) | 5.9.0 | MIT |
| [cffi](https://github.com/python-cffi/cffi) | 2.1.1 | MIT-0, contains [libffi (MIT)](licenses/libffi.txt) |
| [click](https://github.com/pallets/click) | 8.5.1 | BSD-3-Clause |
| [cryptography](https://github.com/pyca/cryptography) | 51.0.1 | Apache-2.0 or BSD-3-Clause, contains [OpenSSL](https://openssl-library.org) 4.1.1 ([Apache-2.0](licenses/Apache-2.0.txt)) and Rust libraries, listed in its `sboms/` folder in the image |
| [Flask](https://github.com/pallets/flask) | 3.1.3 | BSD-3-Clause |
| [gunicorn](https://github.com/benoitc/gunicorn) | 27.0.1 | MIT |
| [itsdangerous](https://github.com/pallets/itsdangerous) | 2.2.0 | BSD-3-Clause |
| [Jinja2](https://github.com/pallets/jinja) | 3.1.6 | BSD-3-Clause |
| [MarkupSafe](https://github.com/pallets/markupsafe) | 3.0.4 | BSD-3-Clause |
| [paho-mqtt](https://github.com/eclipse-paho/paho.mqtt.python) | 2.2.0 | EPL-2.0 or BSD-3-Clause (Eclipse Distribution License 1.0), used here under BSD-3-Clause |
| [pyasn1](https://github.com/pyasn1/pyasn1) | 0.6.5 | BSD-2-Clause |
| [pyasn1_modules](https://github.com/pyasn1/pyasn1-modules) | 0.4.2 | BSD-2-Clause |
| [pycparser](https://github.com/eliben/pycparser) | 3.12 | BSD-3-Clause |
| [pyOpenSSL](https://github.com/pyca/pyopenssl) | 26.5.1 | Apache-2.0 |
| [PyYAML](https://github.com/yaml/pyyaml) | 6.0.5 | MIT, contains LibYAML (MIT) |
| [typing_extensions](https://github.com/python/typing_extensions) | 4.16.0 | PSF-2.0 |
| [webauthn](https://github.com/duo-labs/py_webauthn) | 2.8.0 | BSD-3-Clause |
| [Werkzeug](https://github.com/pallets/werkzeug) | 3.1.9 | BSD-3-Clause |

### Base system

| Component | License | Text in the image |
|---|---|---|
| [Python](https://www.python.org) 3.12 | PSF-2.0 | `/usr/local/lib/python3.12/LICENSE.txt` |
| [pip](https://github.com/pypa/pip) | MIT | in its `.dist-info` folder, as above |
| [OpenSSH client](https://www.openssh.com) from Debian | BSD and similar | `/usr/share/doc/openssh-client/copyright` |
| [Debian](https://www.debian.org) 13 packages of the base image [`python:3.12-slim`](https://hub.docker.com/_/python) | various, including GPL-2.0, GPL-3.0 and LGPL | `/usr/share/doc/<package>/copyright` and `/usr/share/common-licenses/` |

`docker run --rm --entrypoint dpkg-query ghcr.io/mikehr03/wake-on-demand:1 -W` lists the Debian packages with their
versions. They are unmodified, and Debian provides their source at
[sources.debian.org](https://sources.debian.org) and [snapshot.debian.org](https://snapshot.debian.org).
