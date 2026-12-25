PREFIX_BIN   ?= $(HOME)/.local/bin
PREFIX_SHARE ?= $(HOME)/.local/share/cloud-id
ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))

.PHONY: install uninstall check test

# Symlink (not copy) so edits in this repo are live immediately.
install:
	mkdir -p $(PREFIX_BIN) $(PREFIX_SHARE)
	ln -sfn $(ROOT)/bin/cloud-id $(PREFIX_BIN)/cloud-id
	ln -sfn $(ROOT)/shell/cloud-id.zsh $(PREFIX_SHARE)/cloud-id.zsh
	@test -f $(HOME)/.config/cloud-id/config.json || \
	  echo "note: copy config/config.example.json to ~/.config/cloud-id/config.json and edit it"

uninstall:
	rm -f $(PREFIX_BIN)/cloud-id $(PREFIX_SHARE)/cloud-id.zsh

check:
	python3 -I -m py_compile bin/cloud-id
	zsh -n shell/cloud-id.zsh

test: check
	python3 -I -m unittest discover -s tests -v
