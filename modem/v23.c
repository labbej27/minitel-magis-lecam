/* Modem V23 : 1200 bauds dans un sens, 75 dans l'autre, et l'on peut echanger les deux en cours d'appel.
   Son a 8000 echantillons par seconde, 16 bits. Employe par pont.py (ctypes). Licence MIT.
     gcc -O2 -shared -fPIC -o libv23.so v23.c -lm */
#include <math.h>
#include <stdint.h>
#include <stdlib.h>

#define FE 8000.0
#define FMAX 108
enum { FILE_ = 8192 };

static const struct { double f1, f0, bit; int large; } VOIE[2] = {
    {390, 450, FE / 75, 106},                                    /* 75 bauds */
    {1300, 2100, FE / 1200, 7},                                  /* 1200 bauds */
};

typedef struct {
    int recue, emise;                                            /* voies : 0 = 75 bauds, 1 = 1200 */
    /* emission : 1 depart, 8 bits (parite comprise), 1 arret */
    uint8_t file[FILE_]; int debut, fin, trame, ntrame, bit;
    double phase, reste, ampli;
    /* reception : energie sur chaque frequence pendant un bit, puis lecture au milieu */
    double w[2], x[2][2][FMAX], s[2][2]; int ix, tours;
    double niveau, crete[2], avant, pos; int occupe, rang, val;
    uint8_t oct[1024]; int noct;
} v23_t;

/* appele = 1 : on emet a 1200 et on recoit a 75. Se rappelle en cours d'appel : ce qui reste a emettre est garde. */
void v23_regle(v23_t *c, int appele, float dbm)
{
    c->emise = appele; c->recue = !appele;
    c->ntrame = 0; c->bit = 1; c->reste = 0;
    c->ampli = 32767 * pow(10, (dbm - 3.14) / 20);
    for (int k = 0; k < 2; k++) for (int q = 0; q < 2; q++) { c->s[k][q] = 0; for (int i = 0; i < FMAX; i++) c->x[k][q][i] = 0; }
    c->ix = 0; c->niveau = 0; c->avant = 1; c->occupe = 0;
}
v23_t *v23_cree(void) { v23_t *c = calloc(1, sizeof *c); if (c) v23_regle(c, 1, -14); return c; }
void v23_libere(v23_t *c) { free(c); }

int v23_ecrit(v23_t *c, const uint8_t *d, int n)
{
    int i;
    for (i = 0; i < n; i++) { int s = (c->fin + 1) % FILE_; if (s == c->debut) break; c->file[c->fin] = d[i]; c->fin = s; }
    return i;
}
/* Caracteres pas encore commences ; celui en cours n'est pas compte */
int v23_reste(const v23_t *c) { return (c->fin - c->debut + FILE_) % FILE_; }

/* Oublie ce qui reste a emettre ; le caractere en cours se termine */
void v23_vide(v23_t *c) { c->debut = c->fin; }

void v23_son(v23_t *c, int16_t *a, int n)
{
    for (int i = 0; i < n; i++) {
        if (c->reste <= 0) {
            c->reste += VOIE[c->emise].bit;
            if (!c->ntrame && c->debut != c->fin) {
                c->trame = c->file[c->debut] << 1 | 0x200; c->ntrame = 10;
                c->debut = (c->debut + 1) % FILE_;
            }
            c->bit = 1;
            if (c->ntrame) { c->bit = c->trame & 1; c->trame >>= 1; c->ntrame--; }
        }
        c->phase += 2 * M_PI * (c->bit ? VOIE[c->emise].f1 : VOIE[c->emise].f0) / FE;
        if (c->phase > 2 * M_PI) c->phase -= 2 * M_PI;
        a[i] = (int16_t)lrint(c->ampli * sin(c->phase));
        c->reste -= 1;
    }
}

int v23_recoit(v23_t *c, const int16_t *a, int n)
{
    const double f[2] = {VOIE[c->recue].f1, VOIE[c->recue].f0}, bit = VOIE[c->recue].bit;
    const int large = VOIE[c->recue].large;
    c->noct = 0;
    for (int i = 0; i < n; i++) {
        double e[2];
        for (int k = 0; k < 2; k++) {
            c->w[k] += 2 * M_PI * f[k] / FE; if (c->w[k] > 2 * M_PI) c->w[k] -= 2 * M_PI;
            double v[2] = {a[i] * cos(c->w[k]), a[i] * sin(c->w[k])};
            for (int q = 0; q < 2; q++) {
                c->s[k][q] += v[q] - c->x[k][q][c->ix]; c->x[k][q][c->ix] = v[q];
                if (!c->ix) { c->s[k][q] = 0; for (int j = 0; j < large; j++) c->s[k][q] += c->x[k][q][j]; }  /* sans derive */
            }
            e[k] = sqrt(c->s[k][0] * c->s[k][0] + c->s[k][1] * c->s[k][1]) / large;
        }
        c->ix = (c->ix + 1) % large;
        c->niveau += (e[0] + e[1] - c->niveau) / 400;
        double *crete = &c->crete[c->recue];                     /* niveau habituel de l'appelant, garde d'un retournement a l'autre */
        *crete = c->niveau > *crete ? c->niveau : *crete * (1 - 1 / (60 * FE));
        double v = c->niveau < 9 || c->niveau < .35 * *crete ? 1 : e[0] - e[1];     /* sans porteuse : repos */
        if (!c->occupe) {
            if (v < 0 && c->avant >= 0) {                        /* bit de depart, instant exact par interpolation */
                c->occupe = 1; c->rang = -1; c->val = 0;
                c->pos = bit / 2 - 1 + c->avant / (c->avant - v);
            }
        } else if ((c->pos -= 1) <= 0) {
            int b = v - (c->avant - v) * c->pos >= 0;            /* valeur a l'instant voulu */
            if (c->rang < 0) { if (b) c->occupe = 0; }           /* faux depart */
            else if (c->rang < 8) c->val |= b << c->rang;
            else {
                if (b && c->noct < (int)sizeof c->oct) c->oct[c->noct++] = c->val;
                c->occupe = 0;
            }
            c->rang++; c->pos += bit;
        }
        c->avant = v;
    }
    return c->noct;
}
const uint8_t *v23_octets(const v23_t *c) { return c->oct; }

/* Amplitude efficace du son autour de chaque frequence, puis en tout */
void v23_niveaux(const int16_t *a, int n, const float *f, int nf, float *o)
{
    double e = 0;
    for (int i = 0; i < n; i++) e += (double)a[i] * a[i];
    for (int k = 0; k < nf; k++) {
        double r = 0, q = 0, w = 2 * M_PI * f[k] / FE;
        for (int i = 0; i < n; i++) { r += a[i] * cos(w * i); q += a[i] * sin(w * i); }
        o[k] = sqrt(2 * (r * r + q * q)) / n;
    }
    o[nf] = sqrt(e / n);
}
