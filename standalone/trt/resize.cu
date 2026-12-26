// Exact 3:2 area resampling. Each output covers four samples with
// weights (2,1) or (1,2) along each axis. Denominator 9 has no half ties.
extern "C" __global__ void area_rgb(const uchar4 *src, unsigned char *out) {
    int x = blockIdx.x * blockDim.x + threadIdx.x;
    int y = blockIdx.y * blockDim.y + threadIdx.y;
    if (x >= 1280 || y >= 720) return;
    int sx = (x / 2) * 3 + (x % 2) * 2;
    int sy = (y / 2) * 3 + (y % 2) * 2;
    int i = sy * 1920 + sx;
    int dx = x % 2 ? -1 : 1;
    int dy = y % 2 ? -1920 : 1920;
    uchar4 a = src[i], b = src[i+dx], c = src[i+dy], d = src[i+dy+dx];
    int o = (y * 1280 + x) * 3;
    out[o]   = (4*a.z + 2*b.z + 2*c.z + d.z + 4) / 9;
    out[o+1] = (4*a.y + 2*b.y + 2*c.y + d.y + 4) / 9;
    out[o+2] = (4*a.x + 2*b.x + 2*c.x + d.x + 4) / 9;
}
