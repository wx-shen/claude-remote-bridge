.PHONY: build test lint install app install-app release

release:
	bash scripts/release.sh

app: build
	bash apps/macos/build.sh

install-app: install
	bash apps/macos/build.sh install

.DEFAULT_GOAL := build

build:
	cargo build --locked --release

test: build
	cargo test --locked
	/usr/bin/python3 -I tests.py

lint:
	cargo fmt --check
	cargo clippy --locked --all-targets -- -D warnings
	ruff check gateway.py runtime tests.py install.py plugins plugins/claude-gcp/bridge plugins/claude-gcp/legacy-sshfs

install: test
	/usr/bin/python3 -I install.py
