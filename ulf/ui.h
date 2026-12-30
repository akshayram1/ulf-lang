/* What ui.c (the same on every computer) and the file that draws share. */
#include <stddef.h>
#include <stdint.h>

enum { LABEL = 1, BUTTON, NUMBER, TEXT, SWITCH, ROW, COLUMN };
typedef struct { char *p; size_t n; } words;
/* One thing on the screen. The parts of a row or a column follow it, one level deeper. nth: how many of this kind with this label came before it. */
typedef struct { int kind, depth, nth; words label, value; int64_t number; } item;
typedef struct { item *p; int n, cap; } screen;

extern screen ui_now;
void ui_event(int kind, const char *label, size_t n, int nth, const char *text, size_t size); /* a person did something; text: what a field has now */
void ui_closed(void);
int ui_number(const char *p, size_t n, int64_t *out);
size_t ui_clean(int kind, char *p, size_t n);
enum { MOST = 10000 }; /* bytes in a field */

typedef struct {
    void (*open)(const char *title, int w, int h, int hidden);
    void (*show)(void);
    void (*wait)(void);  /* until something happened */
    void (*close)(void);
    int (*act)(int i, const char *text, size_t n);  /* hidden: use the real control. 0: it cannot be used */
    void (*look)(void);  /* hidden: print what the real controls show */
} ui_back;
void ui_goodbye(void);
extern const ui_back ui_mac;
