// One capture per worker. All calls, including CUDA map/unmap, run on the same thread.
#include <windows.h>
#include <dwmapi.h>
#include <d3d11.h>
#include <dxgi1_2.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <memory>
#include <stdexcept>
#include <string>

using namespace winrt;
using namespace winrt::Windows::Graphics::Capture;
using namespace winrt::Windows::Graphics::DirectX;
using namespace winrt::Windows::Graphics::DirectX::Direct3D11;
using Access = ::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess;

struct GeometryChanged {};

struct Capture {
    HWND hwnd;
    GraphicsCaptureItem item{nullptr};
    com_ptr<ID3D11Device> device;
    com_ptr<ID3D11DeviceContext> ctx;
    com_ptr<ID3D11Texture2D> texture;
    Direct3D11CaptureFramePool pool{nullptr};
    GraphicsCaptureSession session{nullptr};
    int width, height;
    std::shared_ptr<winrt::handle> arrived;
    winrt::event_token token{};
    int64_t latest_stamp = -1, replaced = 0, expired = 0, duplicate = 0;
    double limit_ms = 0, ticks_per_second = 0;

    void enable_latest(double age_ms) {
        if (arrived || !(age_ms > 0)) throw std::runtime_error("Invalid latest mode");
        LARGE_INTEGER freq;
        check_bool(QueryPerformanceFrequency(&freq));
        ticks_per_second = double(freq.QuadPart);
        limit_ms = age_ms;
        // No reference to Capture in the callback: a late notification may
        // outlive stop(). An auto-reset event coalesces bursts without polling.
        auto signal = std::make_shared<winrt::handle>(CreateEventW(nullptr,FALSE,FALSE,nullptr));
        check_bool(bool(*signal));
        token = pool.FrameArrived([signal](auto const&, auto const&) noexcept {
            SetEvent(signal->get());
        });
        arrived = signal;
    }

    void start(HWND target, const LUID &luid, int64_t *interval) {
        hwnd = target;
        com_ptr<IDXGIFactory1> factory;
        check_hresult(CreateDXGIFactory1(__uuidof(IDXGIFactory1), factory.put_void()));
        com_ptr<IDXGIAdapter1> adapter;
        for (UINT i=0;; ++i) {
            adapter = nullptr;
            check_hresult(factory->EnumAdapters1(i, adapter.put()));
            DXGI_ADAPTER_DESC1 d{};
            check_hresult(adapter->GetDesc1(&d));
            if (!memcmp(&d.AdapterLuid, &luid, sizeof(LUID))) break;
        }
        check_hresult(D3D11CreateDevice(adapter.get(), D3D_DRIVER_TYPE_UNKNOWN, nullptr,
            D3D11_CREATE_DEVICE_BGRA_SUPPORT, nullptr, 0, D3D11_SDK_VERSION,
            device.put(), nullptr, ctx.put()));
        D3D11_TEXTURE2D_DESC desc{};
        desc.Width = 1920;
        desc.Height = 1080;
        desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
        desc.ArraySize = desc.MipLevels = desc.SampleDesc.Count = 1;
        desc.Usage = D3D11_USAGE_DEFAULT;
        desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
        check_hresult(device->CreateTexture2D(&desc, nullptr, texture.put()));

        IDirect3DDevice projected{nullptr};
        check_hresult(CreateDirect3D11DeviceFromDXGIDevice(device.as<IDXGIDevice>().get(),
            reinterpret_cast<::IInspectable**>(put_abi(projected))));
        auto interop = get_activation_factory<GraphicsCaptureItem, IGraphicsCaptureItemInterop>();
        check_hresult(interop->CreateForWindow(hwnd, guid_of<GraphicsCaptureItem>(), put_abi(item)));
        auto size = item.Size();
        width = size.Width;
        height = size.Height;
        pool = Direct3D11CaptureFramePool::CreateFreeThreaded(projected,
            DirectXPixelFormat::B8G8R8A8UIntNormalized, 2, size);
        session = pool.CreateCaptureSession(item);
        session.IsCursorCaptureEnabled(false);
        *interval = -1;
        if (auto opt = session.try_as<IGraphicsCaptureSession5>()) {
            opt.MinUpdateInterval(std::chrono::milliseconds(1));
            *interval = opt.MinUpdateInterval().count();
        }
        session.StartCapture();
    }

    bool read(int64_t *stamp) {
        auto frame = pool.TryGetNextFrame();
        if (!frame) return false;
        if (auto newer = pool.TryGetNextFrame()) {
            if (!arrived || newer.SystemRelativeTime() >= frame.SystemRelativeTime())
                frame = std::move(newer);
            ++replaced;
        }
        *stamp = frame.SystemRelativeTime().count();
        if (arrived) {
            if (*stamp <= latest_stamp) { ++duplicate; return false; }
            latest_stamp = *stamp;
            LARGE_INTEGER qpc;
            check_bool(QueryPerformanceCounter(&qpc));
            double age = qpc.QuadPart * 1000.0 / ticks_per_second - *stamp / 10000.0;
            // A compositor timestamp can slightly lead the read. Keep the
            // signed difference in the report and reject gross clock errors.
            if (age < -20.) throw std::runtime_error("WGC/QPC clock mismatch: " + std::to_string(age));
            if (age > limit_ms) { ++expired; return false; }
        }
        auto size = frame.ContentSize();
        if (size.Width != width || size.Height != height)
            throw GeometryChanged{};
        RECT client{}, outer{};
        POINT origin{};
        if (!GetClientRect(hwnd, &client) || client.right != 1920 || client.bottom != 1080 ||
            !ClientToScreen(hwnd, &origin) || !GetWindowRect(hwnd, &outer))
            throw GeometryChanged{};
        if (outer.right-outer.left != width || outer.bottom-outer.top != height)
            check_hresult(DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, &outer, sizeof(outer)));
        int x = origin.x - outer.left, y = origin.y - outer.top;
        if (x<0 || y<0 || x+1920>width || y+1080>height)
            throw GeometryChanged{};
        com_ptr<ID3D11Texture2D> src;
        check_hresult(frame.Surface().as<Access>()->GetInterface(__uuidof(ID3D11Texture2D), src.put_void()));
        D3D11_BOX box{UINT(x),UINT(y),0,UINT(x+1920),UINT(y+1080),1};
        ctx->CopySubresourceRegion(texture.get(),0,0,0,0,src.get(),0,&box);
        return true;
    }
    ~Capture() {
        try { if (arrived) pool.FrameArrived(token); } catch (...) {}
        try { if (session) session.Close(); } catch (...) {}
        try { if (pool) pool.Close(); } catch (...) {}
    }
};

static std::unique_ptr<Capture> cap;
static std::string error;
static bool initialized;
#define API extern "C" __declspec(dllexport)
template<class F> int guard(F fn) noexcept {
    try { return fn(); }
    catch (GeometryChanged const&) { return -2; }
    catch (hresult_error const& e) { error = to_string(e.message()); }
    catch (std::exception const& e) { error = e.what(); }
    catch (...) { error = "Unknown WGC failure"; }
    return -1;
}
API const char* last_error() { return error.c_str(); }
API int start(HWND hwnd, LUID *luid, ID3D11Texture2D **out, int64_t *interval) {
    return guard([&] {
        if (cap) throw std::runtime_error("Capture already active");
        if (!initialized) {
            init_apartment(apartment_type::multi_threaded);
            initialized = true;
        }
        cap = std::make_unique<Capture>();
        cap->start(hwnd, *luid, interval);
        *out = cap->texture.get();
        return 1;
    });
}
API int acquire(int64_t *stamp) {
    return guard([&] { return cap->read(stamp) ? 1 : 0; });
}
API int enable_latest(double ms) {
    return guard([&] { cap->enable_latest(ms); return 1; });
}
API int wait_frame(DWORD ms) {
    return guard([&] {
        if (!cap->arrived) throw std::runtime_error("Latest mode not enabled");
        DWORD rc = WaitForSingleObject(cap->arrived->get(), ms);
        if (rc == WAIT_FAILED) throw_last_error();
        return rc == WAIT_OBJECT_0 ? 1 : 0;
    });
}
API void drop_counts(int64_t *out) {
    out[0] = cap->replaced;
    out[1] = cap->expired;
    out[2] = cap->duplicate;
}
API void stop() {
    cap.reset();
    // Keep the worker's MTA alive across restarts. Free-threaded WGC can
    // finish shutdown on background threads after Session.Close returns.
}
