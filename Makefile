tasks := bootstrap dev clean package test39 test312 browser desktop-test desktop \
         prepare-map collect regional static accounts serve deploy
tasks += world world-offline world-reset
.PHONY: nix-check
.PHONY: help test $(tasks)

help:
	@printf '%s\n' 'Tasks: test $(tasks)' 'Use BACKEND=podman or BACKEND=uv to select a tool.'

$(tasks):
	@sh tools/dev.sh $@

test: test39 test312

nix-check:
	@sh tools/check_nix.sh
