cmake_minimum_required(VERSION 3.22)

#
# This file is generated only once,
# and is not re-generated if converter is called multiple times.
#
# User is free to modify the file as much as necessary
#

# Setup compiler settings
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS ON)



# Define the build type
if(NOT CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE "Debug")
endif()

# Set the project name
set(CMAKE_PROJECT_NAME bootloader)

# Enable compile command to ease indexing with e.g. clangd
set(CMAKE_EXPORT_COMPILE_COMMANDS TRUE)

# Core project settings
project(${CMAKE_PROJECT_NAME})
message("Build type: " ${CMAKE_BUILD_TYPE})

set(CMAKE_C_FLAGS_DEBUG "-O2 -g")

# Enable CMake support for ASM and C languages
enable_language(C ASM)

# Create an executable object type
add_executable(${CMAKE_PROJECT_NAME})

option(USE_BLAKE2S "Use BLAKE2s instead of SHA-256 for measurement" OFF)
option(DEBUG_PRINT_KEYS "Print derived keys over UART (INSECURE, debug only)" OFF)
option(USE_OTP_UDS "Read the UDS from OTP (OFF = all-0xFF placeholder, same as unburned OTP)" ON)
option(SECURE_BOOT "Refuse to boot an app without a valid builder signature" OFF)
set(BOOT_PUBKEY_FILE "" CACHE FILEPATH "Hex Ed25519 public key trusted by secure boot (e.g. builder.pub)")
set(WIPE_SELFTEST 0 CACHE STRING "Fault-injection self-test: 0=off, 1=dirty key buffer, 2=dirty scrubbed SRAM. Expect 'WIPE FAIL'.")

if(DEBUG_PRINT_KEYS)
    message(WARNING "DEBUG_PRINT_KEYS=ON: key material will be printed over UART. Do not use for release builds.")
endif()

if(USE_BLAKE2S)
    target_sources(${CMAKE_PROJECT_NAME} PRIVATE
        Core/Src/measure_blake2s.c
        Core/Src/blake2s-ref.c
    )
else()
    target_sources(${CMAKE_PROJECT_NAME} PRIVATE
        Core/Src/measure_sha256.c
        Core/Src/sha256.c
        Core/Src/hmac.c
        Core/Src/hkdf.c
    )
endif()

# Optimization and section-level linking (pinned for reproducibility)
target_compile_options(${CMAKE_PROJECT_NAME} PRIVATE
    -ffunction-sections
    -fdata-sections
)

# Add STM32CubeMX generated sources
add_subdirectory(cmake/stm32cubemx)

# Link directories setup
target_link_directories(${CMAKE_PROJECT_NAME} PRIVATE
    # Add user defined library search paths
)

# Add sources to executable
target_sources(${CMAKE_PROJECT_NAME} PRIVATE
    # Add user sources here
    Core/Src/boot.c
    Core/Src/transmit.c
    Core/Src/monocypher-ed25519.c
    Core/Src/monocypher.c
    Core/Src/keygen.c
    Core/Src/attest.c
    Core/Src/secureboot.c
    Core/Src/utils.c
)

# Add include paths
target_include_directories(${CMAKE_PROJECT_NAME} PRIVATE
    # Add user defined include paths
)

# Add project symbols (macros)
target_compile_definitions(${CMAKE_PROJECT_NAME} PRIVATE
    # Add user defined symbols
    $<$<BOOL:${DEBUG_PRINT_KEYS}>:DEBUG_PRINT_KEYS>
    USE_OTP_UDS=$<BOOL:${USE_OTP_UDS}>
    WIPE_SELFTEST=${WIPE_SELFTEST}
    SECURE_BOOT=$<BOOL:${SECURE_BOOT}>
)

# Bake the trusted builder public key into the bootloader image
if(SECURE_BOOT)
    if(NOT EXISTS "${BOOT_PUBKEY_FILE}")
        message(FATAL_ERROR "SECURE_BOOT=ON needs -DBOOT_PUBKEY_FILE=<path to builder.pub>")
    endif()
    file(READ "${BOOT_PUBKEY_FILE}" _pk)
    string(STRIP "${_pk}" _pk)
    string(LENGTH "${_pk}" _pk_len)
    if(NOT _pk MATCHES "^[0-9a-fA-F]+$" OR NOT _pk_len EQUAL 64)
        message(FATAL_ERROR "${BOOT_PUBKEY_FILE} must contain 64 hex chars (32-byte Ed25519 public key)")
    endif()
    string(REGEX REPLACE "([0-9a-fA-F][0-9a-fA-F])" "0x\\1," _pk_c "${_pk}")
    file(WRITE "${CMAKE_BINARY_DIR}/generated/boot_pubkey.h"
        "// generated from ${BOOT_PUBKEY_FILE}; do not edit\n#pragma once\n#include <stdint.h>\nstatic const uint8_t BOOT_PUBKEY[32] = {${_pk_c}};\n")
    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${BOOT_PUBKEY_FILE}")
    target_include_directories(${CMAKE_PROJECT_NAME} PRIVATE "${CMAKE_BINARY_DIR}/generated")
    message(STATUS "Secure boot ON, trusted key ${_pk}")
endif()

# Remove wrong libob.a library dependency when using cpp files
list(REMOVE_ITEM CMAKE_C_IMPLICIT_LINK_LIBRARIES ob)

# Add linked libraries
target_link_libraries(${CMAKE_PROJECT_NAME}
    stm32cubemx

    # Add user defined libraries
)

# Produce a raw binary alongside the .elf
add_custom_command(TARGET ${CMAKE_PROJECT_NAME} POST_BUILD
    COMMAND ${CMAKE_OBJCOPY} -O binary
            $<TARGET_FILE:${CMAKE_PROJECT_NAME}>
            ${CMAKE_PROJECT_NAME}.bin
    COMMENT "Generating ${CMAKE_PROJECT_NAME}.bin")