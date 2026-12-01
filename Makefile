CONFIG ?= runtime.json
OPCODE ?= 1
OPCODE_SEED ?=

.PHONY: test-light all runtime random-opcode init clean cleanAll
all: runtime

init:
	@set -C; cat runtime/runtime.example.json > "$(CONFIG)" && echo "Created $(CONFIG). Set the source paths and configure options for your build."

runtime:
	@./build-runtime $(if $(filter 0,$(OPCODE)),--no-opcode) $(if $(TARGET),--target="$(TARGET)") $(if $(OPCODE_SEED),--opcode-seed="$(OPCODE_SEED)") "$(CONFIG)"

random-opcode:
	@./build-runtime $(if $(filter 0,$(OPCODE)),--no-opcode) $(if $(TARGET),--target="$(TARGET)") $(if $(OPCODE_SEED),--opcode-seed="$(OPCODE_SEED)",--random-opcode) "$(CONFIG)"

clean:
	@python3 -B runtime/clean.py $(if $(TARGET),--target="$(TARGET)")

cleanAll:
	@python3 -B runtime/clean.py --all

test-light:
	@PYTHONPATH=tests python3 -B -m unittest \
	    test_clean test_link test_paths test_payload test_precompile test_targets \
	    test_opcode_map.OpcodeMapTests.test_other_php_version_rejected_before_build \
	    test_output.OutputTests.test_duplicate_keys_fail_at_cli \
	    test_output.OutputTests.test_partial_write_keeps_existing_binary \
	    test_output.OutputTests.test_missing_output_directory_fails_before_packaging
