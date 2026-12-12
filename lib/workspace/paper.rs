//! Build from repo root with rustc --edition=2021 --target wasm32-unknown-unknown --crate-type cdylib -O -C panic=abort lib/workspace/paper.rs -o public/iris-paper.wasm
#![no_std]

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    core::arch::wasm32::unreachable()
}

const SIZE: usize = 512;
static mut FIELD: [u8; SIZE * SIZE * 4] = [0; SIZE * SIZE * 4];

fn hash(x: usize, y: usize, seed: u32) -> f32 {
    let v = ((x + y * SIZE) as u32 ^ seed).wrapping_mul(0x45d9f3b);
    let v = (v ^ (v >> 16)).wrapping_mul(0x45d9f3b);
    (v >> 24) as f32
}

// Periodic sampling allows continuous fibres across tiles at any plate size.
fn noise(x: usize, y: usize, step: usize, seed: u32) -> f32 {
    let mask = SIZE / step - 1;
    let lerp = |a: f32, b: f32, n: usize| {
        let t = (n % step) as f32 / step as f32;
        a + (b - a) * t * t * (3.0 - 2.0 * t)
    };
    let row = |j| {
        lerp(
            hash(x / step, j, seed),
            hash((x / step + 1) & mask, j, seed),
            x,
        )
    };
    lerp(row(y / step), row((y / step + 1) & mask), y)
}

// RG = capillary displacement, B = tooth, A = wash density.
#[no_mangle]
pub extern "C" fn paper() -> *mut u8 {
    let ptr = core::ptr::addr_of_mut!(FIELD).cast::<u8>();
    for y in 0..SIZE {
        for x in 0..SIZE {
            let warp = |s| {
                (0.42 * noise(x, y, 4, s) + 0.38 * noise(x, y, 16, s) + 0.2 * hash(x, y, s)) as u8
            };
            let pixel = [
                warp(191),
                warp(773),
                hash(x, y, 1331) as u8,
                (noise(x, y, 64, 7) * 0.54 + noise(x, y, 8, 153) * 0.46) as u8,
            ];
            // Each pixel has four bytes inside this instance's fixed-size linear memory.
            unsafe {
                ptr.add((y * SIZE + x) * 4)
                    .copy_from_nonoverlapping(pixel.as_ptr(), 4)
            }
        }
    }
    ptr
}
