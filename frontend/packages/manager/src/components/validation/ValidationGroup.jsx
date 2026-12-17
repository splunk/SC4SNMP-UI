import React, { Children, cloneElement, isValidElement } from "react";
import PropTypes from 'prop-types';
import {validationGroup} from "../../styles/ValidationStyles";

function ValidationGroup({ children, inputId, labelledBy }) {
    // ControlGroup supplies the label props for the field ahead of its validation messages.
    const contents = inputId || labelledBy
        ? Children.map(children, (child, index) => (
            index === 0 && isValidElement(child)
                ? cloneElement(child, {
                    inputId: inputId ?? child.props.inputId,
                    labelledBy: labelledBy ?? child.props.labelledBy,
                })
                : child
        ))
        : children;

    return <div style={validationGroup}>{contents}</div>;
}

ValidationGroup.propTypes = {
    children: PropTypes.node.isRequired,
    inputId: PropTypes.string,
    labelledBy: PropTypes.string,
};

export default ValidationGroup;
