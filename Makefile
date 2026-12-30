tasks := bootstrap dev clean package test39 test312 browser desktop-test desktop \
         prepare-map collect regional static accounts serve deploy
.PHONY: help test $(tasks)

help:
	@printf '%s\n' 'Tasks: test $(tasks)' 'Use BACKEND=podman or BACKEND=uv to select a tool.'

$(tasks):
	@sh tools/dev.sh $@

test: test39 test312
