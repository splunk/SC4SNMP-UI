const supportedVersions = ['1', '2c', '3'];

export default function validateSnmpFields(fields, { allowInheritedVersion = false } = {}) {
    const { version, port, community, secret, securityEngine } = fields;
    const errors = { version: [], port: [], community: [], secret: [], securityEngine: [] };

    if (!supportedVersions.includes(version) && !(allowInheritedVersion && version === '')) {
        errors.version.push('Select a supported SNMP version.');
    }

    const portValue = port ?? '';
    const isPortValue = typeof portValue === 'string' || typeof portValue === 'number';
    const portText = isPortValue ? String(portValue).trim() : '';
    const portNumber = Number(portText);
    if (!isPortValue || (portText && (!/^[0-9]+$/.test(portText) || portNumber < 1 || portNumber > 65535))) {
        errors.port.push('Port must be an integer from 1 to 65535.');
    }

    const communityText = community ?? '';
    const communityIsBlank = typeof communityText === 'string' && communityText.trim() === '';
    if ((version === '1' || version === '2c') && communityIsBlank) {
        errors.community.push('Community is required for SNMP v1 and v2c.');
    } else if (typeof communityText !== 'string'
        || (communityIsBlank && communityText !== '') || /[^.a-zA-Z0-9_ \t-]/.test(communityText)) {
        errors.community.push('Community contains unsupported characters.');
    }

    const secretText = secret ?? '';
    if (typeof secretText !== 'string' || /[^.a-zA-Z0-9_-]/.test(secretText)) {
        errors.secret.push('Secret contains unsupported characters.');
    } else if (version === '3' && !secretText) {
        errors.secret.push('Secret is required for SNMP v3.');
    }

    const engineId = securityEngine ?? '';
    if (typeof engineId !== 'string' || (engineId !== '' && !/^[0-9A-Fa-f]{10,64}$/.test(engineId))) {
        errors.securityEngine.push('Security engine must be 10 to 64 hexadecimal characters.');
    }
    return errors;
}
