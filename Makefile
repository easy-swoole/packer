CONFIG ?= runtime.json

.PHONY: all runtime init
all: runtime

init:
	@set -C; cat runtime/runtime.example.json > "$(CONFIG)" && echo "已创建 $(CONFIG)，请按需调整源码路径和 configure 参数。"

runtime:
	@./build-runtime $(if $(filter 1,$(OPCODE)),--opcode) $(if $(TARGET),--target="$(TARGET)") "$(CONFIG)"
