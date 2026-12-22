"""RFC 8032 Ed25519 verification only. Public inputs, no secret operations."""
from hashlib import sha512

P = 2**255 - 19
L = 2**252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, -1, P) % P
I = pow(2, (P-1)//4, P)
ZERO = (0, 1, 1, 0)


def decode(encoded):
    value = int.from_bytes(encoded, "little")
    y, sign = value & (2**255-1), value >> 255
    if y >= P:
        raise ValueError
    x2 = (y*y-1) * pow(D*y*y+1, -1, P) % P
    x = pow(x2, (P+3)//8, P)
    if x*x % P != x2:
        x = x*I % P
    if x*x % P != x2 or (not x and sign):
        raise ValueError
    if x & 1 != sign:
        x = P-x
    return x, y, 1, x*y % P


BASE = decode(bytes.fromhex("58"+"66"*31))


def add(a,b):
    x,y,z,t = a
    u,v,w,s = b
    A,B = (y-x)*(v-u) % P, (y+x)*(v+u) % P
    C,H = 2*D*t*s % P, 2*z*w % P
    return ((B-A)*(H-C) % P, (H+C)*(B+A) % P,
            (H-C)*(H+C) % P, (B-A)*(B+A) % P)


def mul(k,point):
    result = ZERO
    while k:
        if k & 1:
            result = add(result,point)
        point = add(point,point)
        k >>= 1
    return result


def equal(a,b):
    return all((a[i]*b[2]-b[i]*a[2]) % P == 0 for i in (0,1))


def verify(public_key,message,signature):
    if len(public_key)!=32 or len(signature)!=64:
        return False
    s = int.from_bytes(signature[32:],"little")
    if s >= L:
        return False
    try:
        A,R = decode(public_key),decode(signature[:32])
    except ValueError:
        return False
    if any(equal(point,ZERO) or not equal(mul(L,point),ZERO) for point in (A,R)):
        return False
    h = int.from_bytes(sha512(signature[:32]+public_key+message).digest(),"little") % L
    return equal(mul(s,BASE),add(R,mul(h,A)))
