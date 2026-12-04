import validateSnmpFields from './ValidateSnmpFields';

const validateInventoryAndGroup = (validationObj) => {

    /*
     'errors' is an object storing error messages for each field.
     Each property is a list of errors for the respective field.
     */

    const snmpErrors = 'version' in validationObj
        ? validateSnmpFields(validationObj, { allowInheritedVersion: 'inGroupConfig' in validationObj })
        : {};
    const errors = {
        groupName: [],
        address: [],
        ...snmpErrors,
        walkInterval: [],
        maxOidToProcess: [],
        profiles: []
    };
    let isValid = Object.values(snmpErrors).every((messages) => messages.length === 0);

    // Validate group name
    if ("groupName" in validationObj){
        if (validationObj.groupName.length === 0){
            errors.groupName.push("Group name is required");
            isValid = false;
        }else if (!validationObj.groupName.match(/^[a-zA-Z0-9_-]+$/) || validationObj.groupName.match(/^[0-9].*$/)){
            isValid = false;
            errors.groupName.push("Group name can consist only of upper and lower english letters, " +
            "numbers and two special characters: '-' and '_'. No spaces are allowed. Group name can't start with a number.");
        }
        if (validationObj.groupName.length > 22){
            isValid = false;
            errors.groupName.push("Group name can have maximum length of 22 characters.");
        }
    }

    // Validate address
    if ("address" in validationObj){
        if (validationObj.address.length === 0){
            const err = (("inGroupConfig" in validationObj || ("inventoryType" in validationObj &&
                validationObj.inventoryType === "Host")) ? "Address or host name is required" : "Group is required")
            errors.address.push(err);
            isValid = false;
        }else if (!validationObj.address.match(/^[.a-zA-Z0-9_-]+$/)){
            isValid = false;
            errors.address.push(`${("inGroupConfig" in validationObj || ("inventoryType" in validationObj &&
                validationObj.inventoryType === "Host")) ? "Address or host name" : "Group"} can consist only of upper and lower english letters, " +
            "numbers and three special characters: '-', '.' and '_'. No spaces are allowed.`);
        }
    }

    // Validate Walk Interval
    if ("walkInterval" in validationObj){
        if (!(Number.isInteger(validationObj.walkInterval)) || (validationObj.walkInterval < 1800 || validationObj.walkInterval > 604800)){
            isValid = false;
            errors.walkInterval.push("Walk Interval number must be an integer in range 1800-604800.");
        }
    }

    // Validate Max OID to process (optional - empty means "use the connector's global default")
    if ("maxOidToProcess" in validationObj){
        const {maxOidToProcess} = validationObj;
        const isEmpty = maxOidToProcess === '' || maxOidToProcess === null || maxOidToProcess === undefined;
        if (!isEmpty && !(Number.isInteger(maxOidToProcess) && maxOidToProcess >= 1)){
            isValid = false;
            errors.maxOidToProcess.push("Max OID to process must be a positive integer, or left empty to use the default.");
        }
    }

    // Validate profiles
    if ("profiles" in validationObj && "initProfiles" in validationObj){
        for (const prof of validationObj.profiles){
            if (!validationObj.initProfiles.includes(prof)){
                isValid = false;
                errors.profiles.push(`${prof} is an invalid profile`);
            }
        }
    }

    return [isValid, errors];
};

export default validateInventoryAndGroup;
