import validateSnmpFields from './ValidateSnmpFields';

const isDigits = (value) => /^\d+$/.test(String(value ?? '').trim());

// Same rules as python's ipaddress: four decimal octets without leading zeros.
const isIPv4 = (address) => {
    const octets = address.split('.');
    return octets.length === 4 && octets.every((part) => /^(0|[1-9]\d{0,2})$/.test(part) && Number(part) <= 255);
};

// IPv6 with optional "::" compression and an optional embedded IPv4 tail (e.g. ::ffff:192.0.2.1).
export const isIPv6 = (address) => {
    if (!address.includes(':') || !/^[0-9a-f:.]+$/i.test(address) || (address.match(/::/g) || []).length > 1) {
        return false;
    }
    const halves = address.split('::');
    const groups = halves.flatMap((half) => (half ? half.split(':') : []));
    let groupCount = groups.length;
    const last = groups[groups.length - 1];
    if (last && last.includes('.')) {
        if (!address.endsWith(last) || !isIPv4(last)) {
            return false;
        }
        groups.pop();
        groupCount += 1; // the IPv4 tail takes the place of two groups
    }
    if (!groups.every((group) => /^[0-9a-f]{1,4}$/i.test(group))) {
        return false;
    }
    return halves.length === 2 ? groupCount < 8 : groupCount === 8;
};

const validateDiscovery = (entry) => {
    const errors = {
        name: [], networkAddress: [], ...validateSnmpFields(entry), frequency: [], deviceRules: [],
    };
    let valid = Object.values(errors).every((messages) => messages.length === 0);
    const fail = (field, message) => {
        errors[field].push(message);
        valid = false;
    };

    if (!entry.name?.trim()) {
        fail('name', 'Name is required.');
    } else if (/^[0-9]/.test(entry.name.trim()) || /[;\s]/.test(entry.name.trim())) {
        fail('name', 'Name cannot start with a digit or contain whitespace or semicolons.');
    }

    try {
        const parts = (entry.networkAddress || '').trim().split('/');
        if (parts.length !== 2 || !/^\d+$/.test(parts[1])) {
            throw new Error();
        }
        const [address, bits] = parts;
        const ipv4 = isIPv4(address);
        const maxBits = ipv4 ? 32 : 128;
        if ((!ipv4 && !isIPv6(address)) || Number(bits) > maxBits) {
            throw new Error();
        }
    } catch {
        fail('networkAddress', 'Enter a valid IPv4 or IPv6 CIDR.');
    }

    if (!isDigits(entry.frequency) || Number(entry.frequency) < 21600) {
        fail('frequency', 'Frequency must be at least 21600 seconds.');
    }
    (entry.deviceRules || []).forEach((rule, index) => {
        const missing = ['name', 'patterns', 'group'].filter((field) => !(rule[field] || '').trim());
        if (missing.length) {
            fail('deviceRules', `Rule ${index + 1}: ${missing.join(', ')} ${missing.length > 1 ? 'are' : 'is'} required.`);
        }
    });
    return [valid, errors];
};

// Defaults match the worker's 40-minute limit, 10 probes and 18 seconds per silent host.
export const isLargeSubnet = (networkAddress, addressBudget = 1200) => {
    const [address, bits, extra] = (networkAddress || '').trim().split('/');
    if (extra !== undefined || !/^\d+$/.test(bits || '')) {
        return false;
    }
    const ipv4 = isIPv4(address);
    const hostBits = (ipv4 ? 32 : 128) - Number(bits);
    if ((!ipv4 && !isIPv6(address)) || hostBits < 0) {
        return false;
    }
    const reservedAddresses = ipv4 ? 2 : 1;
    return (2 ** hostBits) - (hostBits > 1 ? reservedAddresses : 0) > addressBudget;
};

export default validateDiscovery;
