/* {{extension_name}} extension for PHP */

#ifdef HAVE_CONFIG_H
# include <config.h>
#endif

#include "php.h"
#include "ext/standard/info.h"
#include "php_{{extension_name}}.h"
#include "{{extension_name}}_arginfo.h"

/* For compatibility with older PHP versions */
#ifndef ZEND_PARSE_PARAMETERS_NONE
#define ZEND_PARSE_PARAMETERS_NONE() \
	ZEND_PARSE_PARAMETERS_START(0, 0) \
	ZEND_PARSE_PARAMETERS_END()
#endif

{{other_includes | default('') }}

PHP_FUNCTION(test1)
{
	ZEND_PARSE_PARAMETERS_NONE();

	php_printf("The extension %s is loaded and working!\r\n", "{{extension_name}}");
}

PHP_FUNCTION(test2)
{
	char *var = "World";
	size_t var_len = sizeof("World") - 1;
	zend_string *retval;

	ZEND_PARSE_PARAMETERS_START(0, 1)
		Z_PARAM_OPTIONAL
		Z_PARAM_STRING(var, var_len)
	ZEND_PARSE_PARAMETERS_END();

	retval = strpprintf(0, "Hello %s", var);

	RETURN_STR(retval);
}

PHP_RINIT_FUNCTION({{extension_name}})
{
#if defined(ZTS) && defined(COMPILE_DL_{{extension_name | upper}})
	ZEND_TSRMLS_CACHE_UPDATE();
#endif

	return SUCCESS;
}

PHP_MINFO_FUNCTION({{extension_name}})
{
	php_info_print_table_start();
	php_info_print_table_row(2, "{{extension_name}} support", "enabled");
	php_info_print_table_end();
}

// Declare module globals. IMPORTANT!
ZEND_DECLARE_MODULE_GLOBALS({{extension_name}})

PHP_FUNCTION({{extension_name}}_{{target_function}})
{
    php_printf("%s", "Modified {{target_function}}!\n");
	{{other_functionality | default('')}}
    // Execute original {{target_function}}
    {{extension_name | upper}}_G(orig_{{target_function}})(INTERNAL_FUNCTION_PARAM_PASSTHRU);
	return;
}

PHP_MINIT_FUNCTION({{extension_name}})
{
    // Inspired by https://github.com/php/php-src/blob/c658d3c7876ed0269c6b9aef78ff37afa2496145/ext/phar/func_interceptors.c#L878
    
    zend_function *orig;
    {{extension_name | upper}}_G(orig_{{target_function}}) = NULL; 
    if (NULL != (orig = zend_hash_str_find_ptr(CG(function_table), "{{target_function}}", sizeof("{{target_function}}")-1))) {
        // Basically save original {{target_function}} zif_handler as global variable
        {{extension_name | upper}}_G(orig_{{target_function}}) = orig->internal_function.handler;
        // Replace the original {{target_function}} with ours
        orig->internal_function.handler = PHP_FN({{extension_name}}_{{target_function}});
    }
    return SUCCESS;
}

PHP_MSHUTDOWN_FUNCTION({{extension_name}})
{
    // Inspired by https://github.com/php/php-src/blob/c658d3c7876ed0269c6b9aef78ff37afa2496145/ext/phar/func_interceptors.c#L916
    
    zend_function *orig;
    // Restore the original {{target_function}}
    if ({{extension_name | upper}}_G(orig_{{target_function}}) && NULL != (orig = zend_hash_str_find_ptr(CG(function_table), "{{target_function}}", sizeof("{{target_function}}")-1))) {
		orig->internal_function.handler = {{extension_name | upper}}_G(orig_{{target_function}}); 
	} 
	{{extension_name | upper}}_G(orig_{{target_function}}) = NULL;
}

PHP_GINIT_FUNCTION({{extension_name}})
{
    memset({{extension_name}}_globals, 0, sizeof(zend_{{extension_name}}_globals));
}

zend_module_entry {{extension_name}}_module_entry = {
	STANDARD_MODULE_HEADER,
	"{{extension_name}}",					/* Extension name */
	ext_functions,					/* zend_function_entry */
	PHP_MINIT({{extension_name}}),							/* PHP_MINIT - Module initialization */
	PHP_MSHUTDOWN({{extension_name}}),							/* PHP_MSHUTDOWN - Module shutdown */
	PHP_RINIT({{extension_name}}),			/* PHP_RINIT - Request initialization */
	NULL,							/* PHP_RSHUTDOWN - Request shutdown */
	PHP_MINFO({{extension_name}}),			/* PHP_MINFO - Module info */
	PHP_{{extension_name | upper}}_VERSION,		/* Version */
    PHP_MODULE_GLOBALS({{extension_name}}), /* globals descriptor */
    PHP_GINIT({{extension_name}}),   /* globals ctor */
    NULL,
    NULL,
	STANDARD_MODULE_PROPERTIES_EX
};

#ifdef COMPILE_DL_{{extension_name | upper}}
# ifdef ZTS
ZEND_TSRMLS_CACHE_DEFINE()
# endif
ZEND_GET_MODULE({{extension_name}})
#endif