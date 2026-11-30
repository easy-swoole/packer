CONFIG ?= runtime.json
OPCODE ?= 1

.PHONY: all runtime init
all: runtime

init:
	@set -C; cat runtime/runtime.example.json > "$(CONFIG)" && echo "已创建 $(CONFIG)，请按需调整源码路径和 configure 参数。"

runtime:
	@./build-runtime $(if $(filter 0,$(OPCODE)),--no-opcode) $(if $(TARGET),--target="$(TARGET)") "$(CONFIG)"
