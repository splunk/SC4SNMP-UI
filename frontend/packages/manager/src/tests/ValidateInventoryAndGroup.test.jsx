import { describe, expect, it } from '@jest/globals';
import validateInventoryAndGroup from '../components/validation/ValidateInventoryAndGroup';

describe('Inventory device validation', () => {
    it.each([
        { inventoryType: 'Host', version: '2c', community: 'public' },
        { inGroupConfig: true, version: '' },
    ])('accepts IPv6 and port 65535 for %p', (context) => {
        expect(validateInventoryAndGroup({ ...context, address: '2001:db8::1', port: '65535' })[0]).toBe(true);
    });

    it.each(['2001:db8:::1', '2001:db8::1/64', '2001::db8::1'])('rejects malformed IPv6 %s', (address) => {
        expect(validateInventoryAndGroup({ inventoryType: 'Host', address })[1].address).toHaveLength(1);
    });

    it('does not accept IPv6 as a group name', () => {
        expect(validateInventoryAndGroup({ inventoryType: 'Group', address: '2001:db8::1' })[1].address).toHaveLength(1);
    });

    it.each(['0', '65536', '1.5', '1e2', '0xA'])('rejects unsupported port %s', (port) => {
        const [, errors] = validateInventoryAndGroup({
            inventoryType: 'Host', version: '2c', community: 'public', port,
        });
        expect(errors.port).toHaveLength(1);
    });
});
