/*
 * libc_min.c — the handful of freestanding libc primitives the FreeRTOS kernel
 * references (memset/memcpy/memmove). The firmware is built -nostdlib so no C
 * library is linked; these are tiny, auditable byte-wise implementations.
 *
 * Provenance: original to MandalaThread.
 */
#include <stddef.h>

void * memset( void * dst, int c, size_t n )
{
    unsigned char * d = ( unsigned char * ) dst;
    while( n-- )
    {
        *d++ = ( unsigned char ) c;
    }
    return dst;
}

void * memcpy( void * dst, const void * src, size_t n )
{
    unsigned char * d = ( unsigned char * ) dst;
    const unsigned char * s = ( const unsigned char * ) src;
    while( n-- )
    {
        *d++ = *s++;
    }
    return dst;
}

void * memmove( void * dst, const void * src, size_t n )
{
    unsigned char * d = ( unsigned char * ) dst;
    const unsigned char * s = ( const unsigned char * ) src;

    if( d < s )
    {
        while( n-- )
        {
            *d++ = *s++;
        }
    }
    else
    {
        d += n;
        s += n;
        while( n-- )
        {
            *--d = *--s;
        }
    }
    return dst;
}
