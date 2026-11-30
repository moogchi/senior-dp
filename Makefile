BL := bootloader
FW := firmware
TC := cmake/gcc-arm-none-eabi.cmake

.PHONY: all sha blake2 sha-debug blake2-debug firmware clean-bl

all: sha blake2 firmware

# bootloader variants -> bootloader/bin/<mode>/<hash>
sha:          ; $(call bl,build,sha,OFF,OFF)
blake2:       ; $(call bl,build,blake2,ON,OFF)
sha-debug:    ; $(call bl,debug,sha,OFF,ON)
blake2-debug: ; $(call bl,debug,blake2,ON,ON)

# $(call bl,<mode>,<hash>,<USE_BLAKE2S>,<DEBUG_PRINT_KEYS>)
define bl
	cmake -S $(BL) -B $(BL)/bin/$(1)/$(2) -G Ninja \
	  -DCMAKE_TOOLCHAIN_FILE=$(TC) \
	  -DUSE_BLAKE2S=$(3) -DDEBUG_PRINT_KEYS=$(4)
	cmake --build $(BL)/bin/$(1)/$(2)
endef

firmware:
	cmake -S $(FW) -B $(FW)/build -G Ninja -DCMAKE_TOOLCHAIN_FILE=cmake/gcc-arm-none-eabi.cmake
	cmake --build $(FW)/build