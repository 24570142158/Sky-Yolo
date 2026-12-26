// The model emits [1, 4+8, 20160]. No pre-NMS top-k truncation.
constexpr int N = 20160;
using Key = unsigned long long;

extern "C" __global__ void filter(const float* pred, int* sizes, Key* keys, float confidence) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= N) return;
    float best = confidence;
    int cls = -1;
    #pragma unroll
    for (int c=0; c<8; ++c) {
        float s = pred[(4+c)*N+i];
        if (s > best) { best=s; cls=c; }
    }
    if (cls < 0) return;
    int j = atomicAdd(sizes+cls, 1);
    // Preserve OpenCV stable ordering even though compaction uses atomics.
    keys[cls*N+j] = (Key(__float_as_uint(best)) << 32) | unsigned(N-i);
}

struct Box { float x,y,w,h; };
__device__ Box get_box(const float* p, int i) {
    float w=p[2*N+i], h=p[3*N+i];
    return {p[i]-0.5f*w,p[N+i]-0.5f*h,w,h};
}

__device__ bool suppress(Box a, Box b) {
    // OpenCV NMSBoxes uses Rect2d; clip to the client only after suppression.
    double w = fmin(double(a.x)+a.w,double(b.x)+b.w) - fmaxf(a.x,b.x);
    double h = fmin(double(a.y)+a.h,double(b.y)+b.h) - fmaxf(a.y,b.y);
    if (w<=0 || h<=0) return false;
    double inter = w*h;
    return float(inter/(double(a.w)*a.h + double(b.w)*b.h - inter)) > 0.5f;
}

__device__ Key warp_max(Key x) {
    #pragma unroll
    for (int d=16; d; d>>=1) {
        Key other = __shfl_down_sync(0xffffffff, x, d);
        if (other>x) x=other;
    }
    return x;
}

// One 256-thread block for each class. Skip an invalidated candidate only
// when it overlaps a previously SELECTED box, as in greedy CPU NMS.
extern "C" __global__ void greedy(const float* p, const int* sizes, Key* keys, float* result) {
    int cls=blockIdx.x, t=threadIdx.x, n=sizes[cls];
    if (!n) return;
    keys += cls*N;
    __shared__ Key maxima[8], winner;
    __shared__ Box selected;
    for (;;) {
        Key best=0;
        for (int j=t; j<n; j+=256) {
            Key val=keys[j];
            if (val>best) best=val;
        }
        best=warp_max(best);
        if (!(t&31)) maxima[t>>5]=best;
        __syncthreads();
        if (t<32) {
            Key value=warp_max(t<8 ? maxima[t] : 0);
            if (!t) {
                winner=value;
                if (value) {
                    int i=N-int(unsigned(value));
                    Box a=selected=get_box(p,i);
                    float x1=fmaxf(0,a.x), y1=fmaxf(0,a.y-24);
                    float x2=fminf(1280,a.x+a.w), y2=fminf(720,a.y+a.h-24);
                    if (x2>x1 && y2>y1) {
                        int k=atomicAdd(reinterpret_cast<int*>(result),1);
                        float* r=result+7*(k+1);
                        r[0]=__uint_as_float(unsigned(value>>32));
                        r[1]=float(cls); r[2]=float(i);
                        r[3]=x1; r[4]=y1; r[5]=x2; r[6]=y2;
                    }
                }
            }
        }
        __syncthreads();
        if (!winner) break;
        for (int j=t; j<n; j+=256) {
            Key val=keys[j];
            if (val && (val==winner || suppress(selected,get_box(p,N-int(unsigned(val))))))
                keys[j]=0;
        }
        __syncthreads();
    }
}
