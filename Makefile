CONFIG ?= runtime.json
OPCODE ?= 1
OPCODE_SEED ?=

.PHONY: all runtime random-opcode init
all: runtime

init:
	@set -C; cat runtime/runtime.example.json > "$(CONFIG)" && echo "Created $(CONFIG). Set the source paths and configure options for your build."

runtime:
	@./build-runtime $(if $(filter 0,$(OPCODE)),--no-opcode) $(if $(TARGET),--target="$(TARGET)") $(if $(OPCODE_SEED),--opcode-seed="$(OPCODE_SEED)") "$(CONFIG)"

random-opcode:
	@./build-runtime $(if $(filter 0,$(OPCODE)),--no-opcode) $(if $(TARGET),--target="$(TARGET)") $(if $(OPCODE_SEED),--opcode-seed="$(OPCODE_SEED)",--random-opcode) "$(CONFIG)"
