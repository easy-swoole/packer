#include "php.h"
#include "Zend/zend_compile.h"
#include "Zend/zend_stream.h"
#include "Zend/zend.h"
#include <limits.h>
#include <openssl/evp.h>
#include <openssl/crypto.h>

struct protected_file {
    const char *uri;
    const char *aad;
    size_t offset;
    size_t length; /* ciphertext bytes, excluding the IV and tag */
};
extern const unsigned char packer_ciphertext[], packer_ciphertext_end[];
#include "protected-index.inc"

static zend_op_array *(*previous_compile)(zend_file_handle *, int);
#ifdef PACKER_OPCODE
#include "Zend/zend_extensions.h"
extern zend_extension zend_extension_entry;
extern zend_op_array *packer_restore_opcodes(zend_string *, const unsigned char *, size_t, void **);
extern zend_op_array *packer_cached_opcodes(zend_string *, const void *);
ZEND_TLS void *verified[sizeof(protected_files) / sizeof(protected_files[0])];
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
        if (name[0] == '/' || (strstr(name, "://") && strncmp(name, "app://", 6) != 0)) {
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
                  sizeof(protected_files) / sizeof(protected_files[0]), sizeof(protected_files[0]), compare_uri)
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
    if (file->offset > archive_len || archive_len - file->offset < 28 ||
        file->length > archive_len - file->offset - 28 || file->length > INT_MAX) {
        zend_throw_error(NULL, "Invalid protected file extent");
        return NULL;
    }
    const unsigned char *iv = packer_ciphertext + file->offset;
    const unsigned char *tag = iv + 12;
    const unsigned char *cipher = tag + 16;
    unsigned char *plain = safe_emalloc(1, file->length, ZEND_MMAP_AHEAD);
    EVP_CIPHER_CTX *ctx = EVP_CIPHER_CTX_new();
    int written = 0, final = 0;
    bool valid = ctx &&
        EVP_DecryptInit_ex(ctx, EVP_aes_256_gcm(), NULL, package_key, iv) == 1 &&
        EVP_DecryptUpdate(ctx, NULL, &written, (const unsigned char *)file->aad, (int)strlen(file->aad)) == 1 &&
        EVP_DecryptUpdate(ctx, plain, &written, cipher, (int)file->length) == 1 &&
        EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_TAG, 16, (void *)tag) == 1 &&
        EVP_DecryptFinal_ex(ctx, plain + written, &final) == 1 &&
        (size_t)(written + final) == file->length;
    EVP_CIPHER_CTX_free(ctx);
    if (!valid) {
        OPENSSL_cleanse(plain, file->length);
        efree(plain);
        zend_throw_error(NULL, "Authentication failed for %s", file->uri);
        return NULL;
    }

#ifdef PACKER_OPCODE
    zend_op_array *compiled = packer_restore_opcodes(fh->opened_path, plain, file->length, slot);
    OPENSSL_cleanse(plain, file->length);
    efree(plain);
#else
    memset(plain + file->length, 0, ZEND_MMAP_AHEAD);
    fh->buf = (char *)plain; /* Zend owns this buffer through zend_destroy_file_handle. */
    fh->len = file->length;
    zend_op_array *compiled = compile_file(fh, type);
    OPENSSL_cleanse(plain, file->length);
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
