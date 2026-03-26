/* {{extension_name}} extension for PHP */

#ifndef PHP_{{extension_name | upper}}_H
# define PHP_{{extension_name | upper}}_H

extern zend_module_entry {{extension_name}}_module_entry;
# define phpext_{{extension_name}}_ptr &{{extension_name}}_module_entry

# define PHP_{{extension_name | upper}}_VERSION "0.1.0"

# if defined(ZTS) && defined(COMPILE_DL_{{extension_name | upper}})
ZEND_TSRMLS_CACHE_EXTERN()
# endif

#endif	/* PHP_{{extension_name | upper}}_H */

// Inspired by https://github.com/php/php-src/blob/c658d3c7876ed0269c6b9aef78ff37afa2496145/ext/phar/phar_internal.h
// This code register global variables
ZEND_BEGIN_MODULE_GLOBALS({{extension_name}})
	zif_handler orig_{{target_function}};
ZEND_END_MODULE_GLOBALS({{extension_name}})

// I think expose global variables
ZEND_EXTERN_MODULE_GLOBALS({{extension_name}})

#define {{extension_name | upper}}_G(v) ZEND_MODULE_GLOBALS_ACCESSOR({{extension_name}}, v)