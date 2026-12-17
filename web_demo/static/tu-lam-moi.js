// Trang tổng quan tự lấy lại số liệu mỗi 15 giây khi đang được xem.
const khung = document.getElementById("tu-lam-moi");

async function lamMoi() {
    if (document.hidden || khung.contains(document.activeElement)) return;
    try {
        const response = await fetch("/", { headers: { Accept: "text/html" } });
        if (response.redirected) {
            location.reload();
            return;
        }
        if (!response.ok) return;
        const page = new DOMParser().parseFromString(await response.text(), "text/html");
        const moi = page.getElementById("tu-lam-moi");
        if (moi) khung.replaceChildren(...moi.childNodes);
    } catch {
        // Mất mạng tạm thời: giữ số liệu cũ, lần sau lấy lại.
    }
}

setInterval(lamMoi, 15000);
