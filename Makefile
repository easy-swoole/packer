CONFIG ?= runtime.json
OPCODE ?= 1

.PHONY: all runtime init
all: runtime

init:
	@set -C; cat runtime/runtime.example.json > "$(CONFIG)" && echo "Created $(CONFIG). Set the source paths and configure options for your build."

runtime:
	@./build-runtime $(if $(filter 0,$(OPCODE)),--no-opcode) $(if $(TARGET),--target="$(TARGET)") "$(CONFIG)"
