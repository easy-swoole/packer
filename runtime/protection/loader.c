#include "../packer_internal.h"
#include "php.h"
#include "Zend/zend_compile.h"
#include "Zend/zend_stream.h"
#include "Zend/zend.h"
#include <limits.h>
#include <openssl/evp.h>
#include <openssl/crypto.h>

struct protected_file {
    const char *uri;
    unsigned char aad_header[3]; /* Format version, payload kind, access mode. */
    size_t offset;
    size_t size; /* Full record, including IV and tag. */
};
extern const unsigned char packer_ciphertext[], packer_ciphertext_end[];
#include "protected-index.inc"
#define PACKER_PROTECTED_COUNT (sizeof(protected_files) / sizeof(protected_files[0]))
#define PACKER_IV_LEN 12
#define PACKER_TAG_LEN 16
#define PACKER_HEADER_LEN (PACKER_IV_LEN + PACKER_TAG_LEN)

static zend_op_array *(*previous_compile)(zend_file_handle *, int);
#ifdef PACKER_OPCODE
#include "Zend/zend_extensions.h"
extern zend_extension zend_extension_entry;
ZEND_TLS void *verified[PACKER_PROTECTED_COUNT];
static void (*previous_activate)(void);
#else
static zend_result (*previous_startup)(void);
#endif

static int compare_uri(const void *uri, const void *record)
{
    return strcmp(uri, ((const struct protected_file *)record)->uri);
}

static zend_op_array *compile_protected(zend_file_handle *fh, int type)
{
    /* Pre-open only bundle paths and relative includes (which can resolve into the bundle).
     * The stream supplies the canonical opened_path, including in the require_once case. */
    if (!fh->filename) {
        return previous_compile(fh, type);
    }
    if (fh->type == ZEND_HANDLE_FILENAME) {
        const char *name = ZSTR_VAL(fh->filename);
        if (name[0] == '/' || (strstr(name, "://") && strncmp(name, "app://", sizeof("app://") - 1) != 0)) {
            return previous_compile(fh, type);
        }
        if (zend_stream_open(fh) == FAILURE) {
            if (!EG(exception)) {
                zend_message_dispatcher(type == ZEND_REQUIRE ? ZMSG_FAILED_REQUIRE_FOPEN : ZMSG_FAILED_INCLUDE_FOPEN,
                                        ZSTR_VAL(fh->filename));
            }
            return NULL;
        }
    }

    const struct protected_file *file = fh->opened_path
        ? bsearch(ZSTR_VAL(fh->opened_path), protected_files,
                  PACKER_PROTECTED_COUNT, sizeof(protected_files[0]), compare_uri)
        : NULL;
    if (!file) {
        return previous_compile(fh, type);
    }

#ifdef PACKER_OPCODE
    void **slot = &verified[file - protected_files];
    zend_op_array *cached = packer_cached_opcodes(fh->opened_path, *slot);
    if (cached || EG(exception)) {
        return cached;
    }
#endif
    size_t archive_len = (uintptr_t)packer_ciphertext_end - (uintptr_t)packer_ciphertext;
    if (file->offset > archive_len || file->size > archive_len - file->offset ||
        file->size < PACKER_HEADER_LEN || file->size - PACKER_HEADER_LEN > INT_MAX) {
        zend_throw_error(NULL, "Invalid protected file extent");
        return NULL;
    }
    size_t length = file->size - PACKER_HEADER_LEN;
    const unsigned char *iv = packer_ciphertext + file->offset;
    const unsigned char *tag = iv + PACKER_IV_LEN;
    const unsigned char *cipher = tag + PACKER_TAG_LEN;
    unsigned char *plain = safe_emalloc(1, length, ZEND_MMAP_AHEAD);
    EVP_CIPHER_CTX *ctx = EVP_CIPHER_CTX_new();
    int written = 0, final = 0;
    unsigned char key[sizeof(masked_key)];
    for (size_t i = 0; i < sizeof(key); ++i) {
        key[i] = masked_key[i] ^ key_mask[i];
    }
    bool initialized = ctx && EVP_DecryptInit_ex(ctx, EVP_aes_256_gcm(), NULL, key, iv) == 1;
    OPENSSL_cleanse(key, sizeof(key));
    size_t uri_len = strlen(file->uri);
    bool valid = initialized && uri_len <= INT_MAX &&
        EVP_DecryptUpdate(ctx, NULL, &written, file->aad_header, sizeof(file->aad_header)) == 1 &&
        EVP_DecryptUpdate(ctx, NULL, &written, (const unsigned char *)file->uri, (int)uri_len) == 1 &&
        EVP_DecryptUpdate(ctx, plain, &written, cipher, (int)length) == 1 &&
        EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_TAG, PACKER_TAG_LEN, (void *)tag) == 1 &&
        EVP_DecryptFinal_ex(ctx, plain + written, &final) == 1 &&
        (size_t)(written + final) == length;
    EVP_CIPHER_CTX_free(ctx);
    if (!valid) {
        OPENSSL_cleanse(plain, length);
        efree(plain);
        zend_throw_error(NULL, "Protected file authentication failed");
        return NULL;
    }

#ifdef PACKER_OPCODE
    zend_op_array *compiled = packer_restore_opcodes(fh->opened_path, plain, length, slot);
    OPENSSL_cleanse(plain, length);
    efree(plain);
#else
    memset(plain + length, 0, ZEND_MMAP_AHEAD);
    fh->buf = (char *)plain; /* Zend owns this buffer through zend_destroy_file_handle. */
    fh->len = length;
    zend_op_array *compiled = compile_file(fh, type);
    OPENSSL_cleanse(plain, length);
#endif
    return compiled;
}

#ifdef PACKER_OPCODE
/* Request activation follows OPcache startup, so our loader sees bundle includes first. */
static void activate_compiler(void)
{
    memset(verified, 0, sizeof(verified));
    if (previous_activate) {
        previous_activate();
    }
    if (zend_compile_file != compile_protected) {
        previous_compile = zend_compile_file;
        zend_compile_file = compile_protected;
    }
}

void packer_install_protection(void)
{
    previous_activate = zend_extension_entry.activate;
    zend_extension_entry.activate = activate_compiler;
}
#else
static zend_result install_compiler(void)
{
    if (previous_startup && previous_startup() != SUCCESS) {
        return FAILURE;
    }
    previous_compile = zend_compile_file;
    zend_compile_file = compile_protected;
    return SUCCESS;
}

void packer_install_protection(void)
{
    previous_startup = zend_post_startup_cb;
    zend_post_startup_cb = install_compiler;
}
#endif
